import requests
from getpass import getpass

DSPACE_API_BASE_URL = "https://nosmu.scholaris.ca/server/api"

# Module-level state, filled in by login() and read by logout().
# This is what lets both be called with no arguments.
_session = None
_auth_token = None
_csrf_token = None


def login(email=None, password=None, base_url=DSPACE_API_BASE_URL):
    """
    Logs in to the DSpace API.

    Can be called with no arguments (login()), in which case it prompts
    for email and password. Stores the resulting session/tokens internally
    so logout() can be called later with no arguments.
    """
    global _session, _auth_token, _csrf_token

    if email is None:
        email = input("Enter admin email: ")
    if password is None:
        password = getpass("Enter admin password: ")

    auth_endpoint = f"{base_url}/authn/login"

    session = requests.Session()
    session.headers.update({
        "Content-Type": "application/x-www-form-urlencoded",
    })

    try:
        print("Fetching CSRF token from the initial GET request...")
        csrf_response = session.get(base_url, allow_redirects=True)
        print(f"GET status: {csrf_response.status_code}")

        csrf_token = csrf_response.headers.get("DSPACE-XSRF-TOKEN")
        if not csrf_token:
            print("No DSPACE-XSRF-TOKEN header was returned.")
            print("Response headers:")
            for key, value in csrf_response.headers.items():
                print(f"  {key}: {value}")
            raise RuntimeError("CSRF token not found")

        print("CSRF token received.")

        session.cookies.set("XSRF-TOKEN", csrf_token)
        session.headers["X-XSRF-TOKEN"] = csrf_token

        print("Attempting login...")
        response = session.post(
            auth_endpoint,
            data={"user": email, "password": password},
        )
        print(f"Login status: {response.status_code}")
        print(response.text)
        response.raise_for_status()

        auth_token = response.headers.get("Authorization")
        if auth_token:
            print("Successfully obtained authentication token!")
        else:
            print("Login succeeded, but no Authorization header was returned.")

        refreshed_csrf_token = response.headers.get("DSPACE-XSRF-TOKEN") or csrf_token
        if refreshed_csrf_token:
            csrf_token = refreshed_csrf_token
            session.cookies.set("XSRF-TOKEN", csrf_token)
            session.headers["X-XSRF-TOKEN"] = csrf_token
            print("Refreshed CSRF token for subsequent requests.")

        # Save everything for logout() to use later — no arguments needed there.
        _session, _auth_token, _csrf_token = session, auth_token, csrf_token

        # Also expose these under plain names directly, so there's no need
        # to call get_session() separately — they're just usable right away.
        globals()["session"] = session
        globals()["auth_token"] = auth_token
        globals()["csrf_token"] = csrf_token
        return

    except requests.exceptions.HTTPError as http_err:
        print(f"HTTP error occurred: {http_err}")
        if "response" in locals():
            print(f"Response status code: {response.status_code}")
            print(f"Response content: {response.text}")
    except requests.exceptions.ConnectionError as conn_err:
        print(f"Connection error occurred: {conn_err}")
    except Exception as err:
        print(f"An unexpected error occurred: {err}")


def get_session():
    """
    Returns (session, auth_token, csrf_token) from the most recent login(),
    for use by other functions/scripts that need to make authenticated calls.
    """
    return _session, _auth_token, _csrf_token


def logout():
    """
    Logs out of the DSpace API using the session/tokens saved by the
    most recent login() call. No arguments needed.
    """
    global _session, _auth_token, _csrf_token

    if not (_session and _auth_token and _csrf_token):
        print("Logout skipped because no auth token or CSRF token was available.")
        print("(Did you call login() first?)")
        return

    print("Attempting logout...")
    logout_response = _session.post(
        f"{DSPACE_API_BASE_URL}/authn/logout",
        headers={
            "Authorization": f"Bearer {_auth_token}",
            "X-XSRF-TOKEN": _csrf_token,
        },
        allow_redirects=False,
    )
    print("Logout status:", logout_response.status_code)
    if logout_response.status_code in (204, 302):
        print("Logout request accepted by the server.")
    else:
        print("Logout response body:", logout_response.text)

    # Clear state so a stale token isn't reused by accident.
    _session, _auth_token, _csrf_token = None, None, None
    globals()["session"] = None
    globals()["auth_token"] = None
    globals()["csrf_token"] = None


if __name__ == "__main__":
    login()
    # logout() intentionally not called here — call it manually when ready.
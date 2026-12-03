"""
Run this once against the dev instance (after login()) to reveal:
  - The real submission section name the OAIRE form uses
  - Whether that section currently shows dc.contributor.author / relation.isAuthorOfPublication
    as configured fields

This does NOT submit anything meaningful — it creates one empty workspaceitem
so its structure can be inspected, then leaves it in place (unsubmitted) for
manual deletion or reuse. Nothing here should be run against production data.
"""

import json


def resolve_handle_to_uuid(session, auth_token, handle, base_url):
    """
    Resolves a handle like '20.500.14940/5' to its DSpace UUID.
    """
    resp = session.get(
        f"{base_url}/pid/find",
        params={"id": handle},
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    resp.raise_for_status()
    data = resp.json()
    print("Resolved handle ->", json.dumps(data, indent=2)[:500])
    return data.get("uuid") or data.get("id")


def create_empty_workspaceitem(session, auth_token, csrf_token, collection_uuid, base_url):
    """
    Creates one empty workspaceitem in the given collection and returns
    the full response so its section structure can be inspected.
    """
    resp = session.post(
        f"{base_url}/submission/workspaceitems",
        params={"owningCollection": collection_uuid},
        headers={
            "Authorization": f"Bearer {auth_token}",
            "X-XSRF-TOKEN": csrf_token,
            "Content-Type": "application/json",
        },
        data="{}",
    )
    print(f"Create workspaceitem status: {resp.status_code}")
    resp.raise_for_status()
    return resp.json()


def fetch_submission_form_config(session, auth_token, form_name, base_url):
    """
    Fetches the field configuration for a given submission form/section name,
    e.g. 'openaire-publication-page-one-step'. Reveals every configured field,
    its input type, and (for relationship-backed fields) the relationship type
    it's tied to.
    """
    resp = session.get(
        f"{base_url}/config/submissionforms/{form_name}",
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    print(f"Fetch form config status: {resp.status_code}")
    resp.raise_for_status()
    data = resp.json()
    print(json.dumps(data, indent=2))
    return data


def fetch_relationship_type_id(session, auth_token, relationship_type_name, base_url):
    """
    Looks up the numeric relationship type ID for a given relationship name
    (e.g. 'isAuthorOfPublication'), needed to build the
    'will be generated::relationship::<id>::<uuid>' authority convention.
    """
    resp = session.get(
        f"{base_url}/core/relationshiptypes",
        headers={"Authorization": f"Bearer {auth_token}"},
        params={"size": 200},
    )
    print(f"Fetch relationship types status: {resp.status_code}")
    resp.raise_for_status()
    data = resp.json()

    candidates = data.get("_embedded", {}).get("relationshiptypes", [])
    matches = [
        rt for rt in candidates
        if rt.get("leftwardType") == relationship_type_name
        or rt.get("rightwardType") == relationship_type_name
    ]

    for rt in matches:
        print(json.dumps(rt, indent=2))

    if len(matches) == 1:
        return matches[0]["id"]
    if len(matches) > 1:
        print(f"Multiple relationship types matched '{relationship_type_name}' — inspect output above to pick the right id.")
    else:
        print(f"No relationship type found matching '{relationship_type_name}'.")
    return None


def fetch_entity_type(session, auth_token, entity_type_href):
    """
    Fetches an entity type (e.g. Person, Publication, OrgUnit) by its href,
    to identify which numeric entity type ID corresponds to which label.
    """
    resp = session.get(
        entity_type_href,
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    print(f"Fetch entity type status: {resp.status_code}")
    resp.raise_for_status()
    data = resp.json()
    print(json.dumps(data, indent=2))
    return data


def fetch_item_uuid_for_workspaceitem(session, auth_token, workspaceitem_id, base_url):
    """
    Workspaceitems have an underlying in-progress Item from creation.
    Relationships need this Item's UUID, not the workspaceitem's own numeric id.
    """
    resp = session.get(
        f"{base_url}/submission/workspaceitems/{workspaceitem_id}/item",
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    print(f"Fetch item status: {resp.status_code}")
    resp.raise_for_status()
    data = resp.json()
    print(json.dumps(data, indent=2)[:500])
    return data.get("uuid")


def fetch_item_metadata(session, auth_token, item_uuid, base_url):
    """
    Fetches an item's full metadata as DSpace renders it — including virtual
    entries generated from relationships — to see actual combined author order.
    """
    resp = session.get(
        f"{base_url}/core/items/{item_uuid}",
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    print(f"Fetch item metadata status: {resp.status_code}")
    resp.raise_for_status()
    data = resp.json()
    authors = data.get("metadata", {}).get("dc.contributor.author", [])
    print("dc.contributor.author (as rendered):")
    for entry in authors:
        print(f"  place={entry.get('place')}  value={entry.get('value')!r}  authority={entry.get('authority')}")
    return data


def fetch_vocabulary_entries(session, auth_token, vocabulary_name, base_url, query=""):
    """
    Fetches entries from a controlled vocabulary (e.g. 'nosm_openaire_types')
    to see valid values/format before submitting a closed-dropdown field.
    """
    resp = session.get(
        f"{base_url}/submission/vocabularies/{vocabulary_name}/entries",
        params={"query": query} if query else {},
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    print(f"Fetch vocabulary status: {resp.status_code}")
    resp.raise_for_status()
    data = resp.json()
    entries = data.get("_embedded", {}).get("entries", [])
    for entry in entries[:20]:
        print(f"  display={entry.get('display')!r}  value={entry.get('value')!r}  authority={entry.get('authority')}")
    return data


if __name__ == "__main__":
    # Requires dspace_auth.py's login() to have already been run in this
    # session, or adjust to import and call it here.
    print("This script expects session, auth_token, csrf_token to already exist")
    print("(e.g. run via: python -i inspect_submission_structure.py after login())")
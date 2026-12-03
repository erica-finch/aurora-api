"""
Reads a CSV of publication records and ingests each row into DSpace:
  1. Resolve the row's collection (UUID or handle) to a UUID
  2. Create an empty workspaceitem in that collection
  3. Populate authors, editors, and all other mapped metadata fields
  4. Check for remaining validation errors
  5. If clean, submit to workflow; if not, leave it in the workspace for
     manual review rather than force-submitting incomplete data

One row failing (an exception anywhere in its processing) is caught and
logged, and the loop continues to the next row — a single bad record
shouldn't block the rest of a batch.
"""

import csv

from inspect_submission_structure import (
    resolve_handle_to_uuid,
    create_empty_workspaceitem,
    fetch_item_uuid_for_workspaceitem,
)
from ingest_records import ingest_record, submit_to_workflow


def resolve_collection_uuid(session, auth_token, collection_ref, base_url):
    """
    Accepts either a UUID or a handle (e.g. '20.500.14940/5') and returns
    a UUID either way.
    """
    if "/" in collection_ref:
        return resolve_handle_to_uuid(session, auth_token, collection_ref, base_url)
    return collection_ref


import sys

_last_results = []


def deposit(csv_path, submit=False):
    """
    Simple entry point for a full CSV ingest run.

    Usage:
        python -i dspace_auth.py
        >>> login()
        >>> deposit("test.csv")          # dry run — populates but doesn't submit
        >>> submit_all()                 # submits everything that populated cleanly

    submit=True runs deposit + workflow submission in one call, skipping the
    review step — only use this once you already trust the CSV/matching.
    """
    global _last_results
    main = sys.modules["__main__"]
    _last_results = ingest_csv(
        csv_path, main.session, main.auth_token, main.csrf_token,
        main.DSPACE_API_BASE_URL, submit=submit,
    )
    return _last_results


def submit_all():
    """
    Submits every workspaceitem from the most recent deposit() call that
    populated cleanly but wasn't yet submitted (i.e. deposit() was run with
    submit=False). Safe to call again — already-submitted or errored rows
    are skipped with a message rather than re-processed.
    """
    global _last_results
    main = sys.modules["__main__"]

    if not _last_results:
        print("No results to submit — run deposit(csv_path) first.")
        return

    for r in _last_results:
        if r["status"] == "populated_not_submitted":
            submit_to_workflow(
                main.session, main.auth_token, main.csrf_token,
                r["workspaceitem_id"], main.DSPACE_API_BASE_URL,
            )
            r["status"] = "submitted"
        elif r["status"] == "submitted":
            print(f"Row {r['row_number']} already submitted, skipping.")
        else:
            print(f"Row {r['row_number']} status is {r['status']!r} — not submitting.")


def export_results(output_path=None):
    """
    Exports the results of the most recent deposit() call to a CSV file —
    every original column, plus columns showing what happened during ingest.

    output_path: if not given, defaults to 'deposit_results.csv' in the
        current directory.
    """
    global _last_results

    if not _last_results:
        print("No results to export — run deposit(csv_path) first.")
        return None

    output_path = output_path or "deposit_results.csv"

    original_columns = list(_last_results[0]["row"].keys())
    extra_columns = [
        "deposit_status",
        "workspaceitem_id",
        "item_uuid",
        "validation_errors",
        "exception_message",
    ]
    fieldnames = original_columns + extra_columns

    with open(output_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for r in _last_results:
            out_row = dict(r["row"])  # copy of all original columns/values
            out_row["deposit_status"] = r.get("status", "")
            out_row["workspaceitem_id"] = r.get("workspaceitem_id", "")
            out_row["item_uuid"] = r.get("item_uuid", "")

            errors = r.get("errors")
            out_row["validation_errors"] = "; ".join(
                e.get("message", str(e)) for e in errors
            ) if errors else ""

            out_row["exception_message"] = r.get("error", "")

            writer.writerow(out_row)

    print(f"Exported {len(_last_results)} rows to {output_path}")
    return output_path


# Columns where multiple values are expected, and therefore should use ||
# as the separator — used by check_delimiters() to flag likely mistakes.
REPEATABLE_COLUMNS = [
    "dc.contributor.author",
    "dc.contributor.editor",
    "author_uuids",
    "editor_uuids",
    "dc.subject",
    "dc.subject.mesh",
    "dc.rights",
    "oaire.license.condition",
    "dc.type",
]


def check_delimiters(csv_path):
    """
    Scans a CSV for cells in known repeatable columns that look like they
    used ';' instead of '||' to separate multiple values — the mistake
    that caused Row 7 to collapse 12 authors into one unmatched string.

    Heuristic: a cell containing ';' but no '||' is flagged, since a
    correctly-delimited repeatable cell with multiple values should show
    '||', and a single value legitimately containing ';' (rare, but
    possible in a title-like field) wouldn't be in REPEATABLE_COLUMNS
    to begin with.

    Prints any suspicious cells found. Returns True if none were found
    (safe to proceed), False otherwise.
    """
    clean = True

    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row_number, row in enumerate(reader, start=1):
            for column in REPEATABLE_COLUMNS:
                value = row.get(column, "")
                if ";" in value and "||" not in value:
                    clean = False
                    print(f"Row {row_number}, column '{column}': looks like ';' was used instead of '||'")
                    print(f"  value: {value!r}")

    if clean:
        print(f"No delimiter issues found in {csv_path}.")
    else:
        print(f"\nFix the cells above (replace ';' with '||') before running deposit().")

    return clean


def ingest_csv(csv_path, session, auth_token, csrf_token, base_url, submit=True):
    """
    submit=True: successfully-populated records are submitted to workflow.
    submit=False: dry run — builds and populates each workspaceitem but
        stops short of submitting, so results can be reviewed manually
        in the DSpace UI first.

    Returns a list of per-row result dicts, so the whole batch's outcome
    can be inspected afterward without re-reading terminal output.
    """
    results = []

    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row_number, row in enumerate(reader, start=1):
            title = row.get("dc.title", "(no title)")
            print(f"\n=== Row {row_number}: {title!r} ===")

            result = {"row_number": row_number, "title": title, "status": None, "row": row}

            try:
                collection_uuid = resolve_collection_uuid(
                    session, auth_token, row["collection"], base_url
                )

                ws_item = create_empty_workspaceitem(
                    session, auth_token, csrf_token, collection_uuid, base_url
                )
                workspaceitem_id = ws_item["id"]
                result["workspaceitem_id"] = workspaceitem_id

                item_uuid = fetch_item_uuid_for_workspaceitem(
                    session, auth_token, workspaceitem_id, base_url
                )
                result["item_uuid"] = item_uuid

                ingest_record(
                    row, session, auth_token, csrf_token,
                    workspaceitem_id, item_uuid, base_url,
                )

                # Re-fetch to check for remaining validation errors
                resp = session.get(
                    f"{base_url}/submission/workspaceitems/{workspaceitem_id}",
                    headers={"Authorization": f"Bearer {auth_token}"},
                )
                resp.raise_for_status()
                errors = resp.json().get("errors", [])

                if errors:
                    print(f"Row {row_number}: left in workspace — validation errors remain:")
                    for err in errors:
                        print(f"  {err}")
                    result["status"] = "left_in_workspace_errors"
                    result["errors"] = errors
                elif submit:
                    submit_to_workflow(session, auth_token, csrf_token, workspaceitem_id, base_url)
                    result["status"] = "submitted"
                else:
                    print(f"Row {row_number}: populated cleanly, not submitted (dry run).")
                    result["status"] = "populated_not_submitted"

            except Exception as e:
                print(f"Row {row_number}: FAILED — {e}")
                result["status"] = "exception"
                result["error"] = str(e)

            results.append(result)

    print("\n=== Summary ===")
    for r in results:
        print(f"  Row {r['row_number']} ({r['title']!r}): {r['status']}")

    return results
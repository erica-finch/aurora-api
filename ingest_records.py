"""
Ingests a single CSV record into DSpace, preserving author order while
mixing plain-text authors with relationship-linked (Person entity) authors —
matching how the manual submission form's author lookup behaves.

Confirmed against the dev instance:
  - Submission section for authors: openaire-publication-page-one-step
  - Metadata field:                  dc.contributor.author
  - Relationship type (Person):      id 1 (isAuthorOfPublication)

NOT yet confirmed:
  - Where oaire.citation.*, dc.rights, dc.subject, etc. belong (assumed to be
    openaire-publication-page-two-step, based on it appearing empty in the
    workspaceitem response — run fetch_submission_form_config against that
    section name to confirm before a real batch run).
"""

import json

from author_matching import match_names_to_uuids

AUTHOR_SECTION = "openaire-publication-page-one-step"
AUTHOR_FIELD = "dc.contributor.author"
AUTHOR_RELATIONSHIP_TYPE_ID = 1

EDITOR_SECTION = "openaire-publication-page-one-step"
EDITOR_FIELD = "dc.contributor.editor"
EDITOR_RELATIONSHIP_TYPE_ID = 19  # isEditorOfPublication, Person variant (entitytypes/3)


def parse_delimited(value, delimiter="||"):
    """Splits a CSV cell into an ordered list, trimming whitespace."""
    if not value:
        return []
    return [part.strip() for part in value.split(delimiter) if part.strip()]


def build_simple_metadata_op(section, field, value, is_first_value=False):
    """
    Builds a single JSON Patch 'add' operation for a plain metadata field.

    is_first_value=True: field doesn't exist yet on this item — must be
        initialized with the whole-array form (path targets the field
        itself, value is a list containing one entry).
    is_first_value=False: field already has at least one value — safe
        to append using '-'.
    """
    entry = {"value": value, "language": None, "authority": None, "confidence": -1}
    if is_first_value:
        return {
            "op": "add",
            "path": f"/sections/{section}/{field}",
            "value": [entry],
        }
    return {
        "op": "add",
        "path": f"/sections/{section}/{field}/-",
        "value": entry,
    }


def build_name_field_op(section, field, name_value, is_first_value=False):
    """
    Builds a single plain-text 'add' operation for a name-type field
    (author or editor), using the correct whole-array-init form if this
    is the first entry being added to a fresh item.
    """
    return build_simple_metadata_op(section, field, name_value, is_first_value)


def ingest_name_field(names, uuid_matches, relationship_type_id, section, field,
                       session, auth_token, csrf_token,
                       workspaceitem_id, item_uuid, base_url, field_already_initialized=False):
    """
    Adds names (authors or editors) in order, one at a time — plain-text via
    metadata PATCH, matched entries via a relationship — so DSpace's
    place-by-call-order behavior produces the correct final sequence.
    """
    initialized = field_already_initialized

    for name_value, matched_uuid in zip(names, uuid_matches):
        if matched_uuid:
            create_relationship(
                session, auth_token, csrf_token,
                item_uuid, matched_uuid,
                relationship_type_id=relationship_type_id,
                left_place=None,
                base_url=base_url,
            )
            initialized = True
        else:
            op = [build_name_field_op(section, field, name_value, is_first_value=not initialized)]
            submit_patch(session, auth_token, csrf_token, workspaceitem_id, op, base_url)
            initialized = True


def ingest_record(row, session, auth_token, csrf_token, workspaceitem_id, item_uuid, base_url):
    """
    row: a dict for one CSV record (as read by csv.DictReader), expected to
         contain 'dc.contributor.author', 'dc.contributor.editor' (both ||
         delimited, ordered), and 'author_uuids', 'editor_uuids' (both ||
         delimited, unordered, possibly incomplete — matched by name against
         each list independently).

    Assumes the workspaceitem and its underlying item already exist.
    Only handles authors + editors for now — other fields (title, date,
    type, etc.) still need their own handling added here.
    """
    authors = parse_delimited(row.get("dc.contributor.author", ""))
    editors = parse_delimited(row.get("dc.contributor.editor", ""))
    author_uuid_pool = parse_delimited(row.get("author_uuids", ""))
    editor_uuid_pool = parse_delimited(row.get("editor_uuids", ""))

    author_matches, _ = match_names_to_uuids(
        authors, session, auth_token, author_uuid_pool, base_url
    )
    editor_matches, _ = match_names_to_uuids(
        editors, session, auth_token, editor_uuid_pool, base_url
    )
    # Separate columns mean each list is matched against its own candidate
    # pool independently — no ambiguity about which pool a UUID "belongs" to,
    # and a person appearing in both lists (e.g. authored a chapter, also
    # edited the volume) is naturally handled correctly since their UUID can
    # simply appear in both columns.

    print("Author -> matched UUID:")
    for name, matched in zip(authors, author_matches):
        print(f"  {name!r:30} -> {matched}")
    print("Editor -> matched UUID:")
    for name, matched in zip(editors, editor_matches):
        print(f"  {name!r:30} -> {matched}")

    ingest_name_field(authors, author_matches, AUTHOR_RELATIONSHIP_TYPE_ID,
                      AUTHOR_SECTION, AUTHOR_FIELD,
                      session, auth_token, csrf_token, workspaceitem_id, item_uuid, base_url)

    if EDITOR_RELATIONSHIP_TYPE_ID is None and any(editor_matches):
        print("WARNING: editor UUID matches found, but EDITOR_RELATIONSHIP_TYPE_ID isn't set yet.")
        print("Run fetch_relationship_type_id(session, auth_token, 'isEditorOfPublication', base_url) and set it.")
    else:
        ingest_name_field(editors, editor_matches, EDITOR_RELATIONSHIP_TYPE_ID,
                          EDITOR_SECTION, EDITOR_FIELD,
                          session, auth_token, csrf_token, workspaceitem_id, item_uuid, base_url)

    ingest_simple_fields(row, session, auth_token, csrf_token, workspaceitem_id, base_url)



# CSV column -> (section, field, is_controlled_vocabulary)
# is_controlled_vocabulary=True means the field is a closed dropdown backed by
# a DSpace vocabulary — real CSV values need to match a vocabulary "value"
# string exactly (check fetch_vocabulary_entries before running real data
# through this for: dc.language.iso, oaire.version, dc.rights,
# oaire.license.condition).
SIMPLE_FIELD_MAP = {
    "dc.title":                  ("openaire-publication-page-one-step", "dc.title", False),
    "dc.date.issued":            ("openaire-publication-page-one-step", "dc.date.issued", False),
    "dc.language.iso":           ("openaire-publication-page-one-step", "dc.language.iso", True),
    "dc.publisher":              ("openaire-publication-page-one-step", "dc.publisher", False),
    "dc.relation.hasversion":    ("openaire-publication-page-one-step", "dc.relation.hasversion", False),
    "dc.type":                   ("openaire-publication-page-one-step", "dc.type", True),
    "dc.identifier.pmid":        ("openaire-publication-page-one-step", "dc.identifier.pmid", False),
    "oaire.citation.title":      ("openaire-publication-page-one-step", "oaire.citation.title", False),
    "oaire.citation.volume":     ("openaire-publication-page-one-step", "oaire.citation.volume", False),
    "oaire.citation.issue":      ("openaire-publication-page-one-step", "oaire.citation.issue", False),
    "oaire.citation.startPage":  ("openaire-publication-page-one-step", "oaire.citation.startPage", False),
    "oaire.citation.endPage":    ("openaire-publication-page-one-step", "oaire.citation.endPage", False),
    "oaire.version":             ("openaire-publication-page-one-step", "oaire.version", True),

    "dc.description.abstract":   ("openaire-publication-page-two-step", "dc.description.abstract", False),
    "dc.rights":                 ("openaire-publication-page-two-step", "dc.rights", True),
    "dc.rights.holder":          ("openaire-publication-page-two-step", "dc.rights.holder", False),
    "dc.subject":                ("openaire-publication-page-two-step", "dc.subject", False),
    "dc.subject.mesh":           ("openaire-publication-page-two-step", "dc.subject.mesh", False),
    "oaire.license.condition":   ("openaire-publication-page-two-step", "oaire.license.condition", True),
}

def _stored_values(response, section, field):
    """
    Values currently stored for a field, as reported in the 'sections' part of
    a PATCH response. Returns an empty list if the field isn't there.
    """
    section_data = (response or {}).get("sections", {}).get(section, {})
    if not isinstance(section_data, dict):
        return []
    entries = section_data.get(field, []) or []
    return [e.get("value") for e in entries if isinstance(e, dict)]


def ingest_simple_fields(row, session, auth_token, csrf_token, workspaceitem_id, base_url, verify=True, verbose=False):
    """
    Adds every mapped simple field from SIMPLE_FIELD_MAP that has a non-empty
    value in this CSV row. Handles || delimited repeatable values the same
    way authors/editors are handled: first value uses the init form, later
    ones append.

    Controlled-vocabulary fields (is_controlled_vocabulary=True) are sent
    as-is (the raw CSV string) — this assumes the CSV value already exactly
    matches a valid vocabulary 'value' string. If a vocabulary rejects a
    value, that's a data-normalization problem to fix in the CSV, not a
    code problem — check fetch_vocabulary_entries for the relevant
    vocabulary name (see each field's form config) if a PATCH here fails.

        verify=True: after every PATCH, the response's sections are checked.
      - [MISSING] means the field just sent is not present in the response
        (it was not stored by its own PATCH).
      - [LOST] means a field confirmed present earlier is gone after a later
        PATCH, naming the PATCH that removed it.
    verbose=True also prints a line for every field that checks out.
 
    Returns the list of problem descriptions (empty if everything checked out).
    """

    sent = {}          # (section, field) -> values sent so far (a first-value PATCH replaces the field)
    confirmed = set()  # (section, field) confirmed present right after their own PATCH
    problems = []
 
    for csv_column, (section, field, is_controlled_vocab) in SIMPLE_FIELD_MAP.items():
        raw_value = row.get(csv_column, "")
        values = parse_delimited(raw_value)
        if not values:
            continue
 
        for i, value in enumerate(values):
            op = [build_simple_metadata_op(section, field, value, is_first_value=(i == 0))]
            response = submit_patch(session, auth_token, csrf_token, workspaceitem_id, op, base_url)
 
            key = (section, field)
            if i == 0:
                sent[key] = [value]
            else:
                sent[key].append(value)
 
            if not verify:
                continue
 
            # 1. Did fields confirmed earlier survive this PATCH?
            for earlier in list(confirmed):
                if earlier == key:
                    continue
                stored_now = _stored_values(response, *earlier)
                if any(v not in stored_now for v in sent[earlier]):
                    msg = (f"{earlier[1]} disappeared after the PATCH for {field} "
                           f"(csv column {csv_column!r})")
                    print(f"  [LOST] {msg}")
                    problems.append(msg)
                    confirmed.discard(earlier)
 
            # 2. Is the field just sent present in this response?
            stored = _stored_values(response, section, field)
            if value in stored:
                confirmed.add(key)
                if verbose:
                    print(f"  [ok] {field}")
            else:
                msg = f"{field} not present after its own PATCH (sent {value!r}, stored {stored!r})"
                print(f"  [MISSING] {msg}")
                problems.append(msg)
                confirmed.discard(key)
 
    if verify:
        if problems:
            print(f"Read-back: {len(problems)} problem(s) found.")
        else:
            print(f"Read-back: all {len(sent)} fields confirmed present.")
    return problems



def create_relationship(session, auth_token, csrf_token, left_item_uuid, right_item_uuid,
                         relationship_type_id, base_url, left_place=None):
    """
    Creates a relationship directly (e.g. publication isAuthorOfPublication person).

    Note: testing confirmed left_place does NOT control final display position —
    call order does (relationships and plain-metadata adds interleave based on
    the sequence they're submitted in, not any place/index parameter). This
    parameter is kept only in case a future DSpace version or config honors it;
    it's not relied upon for ordering.
    """
    left_uri = f"{base_url}/core/items/{left_item_uuid}"
    right_uri = f"{base_url}/core/items/{right_item_uuid}"

    params = {"relationshipType": relationship_type_id}
    if left_place is not None:
        params["leftPlace"] = left_place

    resp = session.post(
        f"{base_url}/core/relationships",
        params=params,
        headers={
            "Authorization": f"Bearer {auth_token}",
            "X-XSRF-TOKEN": csrf_token,
            "Content-Type": "text/uri-list",
        },
        data=f"{left_uri}\n{right_uri}",
    )
    print(f"Create relationship status: {resp.status_code}")
    if resp.status_code >= 400:
        print(resp.text)
    resp.raise_for_status()
    return resp.json()


def submit_patch(session, auth_token, csrf_token, workspaceitem_id, ops, base_url):
    """
    Sends a batch of JSON Patch operations to a workspaceitem.
    """
    resp = session.patch(
        f"{base_url}/submission/workspaceitems/{workspaceitem_id}",
        headers={
            "Authorization": f"Bearer {auth_token}",
            "X-XSRF-TOKEN": csrf_token,
            "Content-Type": "application/json-patch+json",
        },
        data=json.dumps(ops),
    )
    print(f"PATCH status: {resp.status_code}")
    if resp.status_code >= 400:
        print(resp.text)
    resp.raise_for_status()
    return resp.json()


def submit_to_workflow(session, auth_token, csrf_token, workspaceitem_id, base_url):
    """
    Moves a workspaceitem into the collection's review workflow.
    Uses the DSpace convention of POSTing the workspaceitem's own URI
    as a text/uri-list body to /api/workflow/workflowitems.
    """
    workspaceitem_uri = f"{base_url}/submission/workspaceitems/{workspaceitem_id}"
    resp = session.post(
        f"{base_url}/workflow/workflowitems",
        headers={
            "Authorization": f"Bearer {auth_token}",
            "X-XSRF-TOKEN": csrf_token,
            "Content-Type": "text/uri-list",
        },
        data=workspaceitem_uri,
    )
    print(f"Submit to workflow status: {resp.status_code}")
    if resp.status_code >= 400:
        print(resp.text)
    resp.raise_for_status()

    if not resp.text.strip():
        print("Success — server returned an empty body (no workflowitem details to show).")
        return None
    return resp.json()
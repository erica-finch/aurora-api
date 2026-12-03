"""
Matches ordered author-name strings from a publication record against a set
of candidate person-record UUIDs, using person.givenName, person.familyName,
and person.name.variant.

Handles:
  - Author order preserved (input list order = output list order)
  - Fewer/more UUIDs than authors
  - No indication of which UUID belongs to which author position
  - Name reordering ("E. Cameron" == "Cameron, E.")

Does NOT guess beyond that: family name must match exactly (case-insensitive),
and given-name tokens must match or be compatible initials. Ambiguous or
unmatched authors are left unlinked rather than guessed at.
"""

import re
import requests


def normalize_name_parts(name):
    """
    Splits a name string into (family, given), handling both
    'Family, Given' and 'Given Family' formats.
    """
    name = name.strip()
    if "," in name:
        family, given = name.split(",", 1)
    else:
        parts = name.split()
        if len(parts) == 1:
            return parts[0].strip(), ""
        given = " ".join(parts[:-1])
        family = parts[-1]
    return family.strip(), given.strip()


def _given_tokens(given):
    # Strip periods, split on whitespace: "E." -> ["E"], "Erin J." -> ["Erin", "J"]
    return [t for t in re.sub(r"\.", " ", given).split() if t]


def given_names_compatible(given_a, given_b):
    """
    True if given-name tokens match, allowing either side to be
    a single-letter initial of the other (order-position matched).
    """
    tokens_a = _given_tokens(given_a)
    tokens_b = _given_tokens(given_b)

    if not tokens_a or not tokens_b:
        return True  # nothing to compare against — don't penalize a blank given name

    for a, b in zip(tokens_a, tokens_b):
        if a.lower() == b.lower():
            continue
        if len(a) == 1 and b.lower().startswith(a.lower()):
            continue
        if len(b) == 1 and a.lower().startswith(b.lower()):
            continue
        return False
    return True


def names_match(author_string, family, given):
    a_family, a_given = normalize_name_parts(author_string)
    if a_family.lower() != family.lower():
        return False
    return given_names_compatible(a_given, given)


def fetch_person_record(session, auth_token, uuid, base_url):
    """
    Fetches person.givenName, person.familyName, and all person.name.variant
    values for a given item UUID.

    Returns None if the UUID doesn't correspond to any existing item (404) —
    this happens when a CSV's UUID is stale, mistyped, or sourced from a
    different environment than the one being ingested into. A missing
    person record should be treated as "no match", not a fatal error.
    """
    resp = session.get(
        f"{base_url}/core/items/{uuid}",
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    if resp.status_code == 404:
        print(f"WARNING: UUID {uuid} not found on this instance — skipping as a match candidate.")
        return None
    resp.raise_for_status()
    data = resp.json()
    metadata = data.get("metadata", {})

    def values(field):
        return [entry["value"] for entry in metadata.get(field, [])]

    given_list = values("person.givenName")
    family_list = values("person.familyName")
    variants = values("person.name.variant")

    return {
        "uuid": uuid,
        "given": given_list[0] if given_list else "",
        "family": family_list[0] if family_list else "",
        "variants": variants,
    }


def person_name_candidates(person_record):
    """
    All (family, given) name forms this person could plausibly appear under:
    their canonical name plus every name.variant.
    """
    candidates = [(person_record["family"], person_record["given"])]
    for variant in person_record["variants"]:
        candidates.append(normalize_name_parts(variant))
    return candidates


def match_names_to_uuids(names, session, auth_token, uuid_candidates, base_url, already_claimed=None):
    """
    names: ordered list of name strings (authors OR editors)
    uuid_candidates: full pool of candidate UUIDs for this record
    already_claimed: set of UUIDs already assigned elsewhere (e.g. to authors,
                     when this is being called again for editors) — these are
                     skipped so the same person isn't linked twice.

    Returns: (matches, newly_claimed) where matches is a list the same
             length/order as `names`, and newly_claimed is the set of UUIDs
             this call assigned (to be merged into already_claimed for any
             subsequent call on the same record).
    """
    already_claimed = already_claimed or set()
    available_uuids = [u for u in uuid_candidates if u not in already_claimed]

    person_records = [
        record for record in (
            fetch_person_record(session, auth_token, uuid, base_url)
            for uuid in available_uuids
        )
        if record is not None
    ]

    matches = [None] * len(names)
    claimed_this_call = set()

    for name_index, name_string in enumerate(names):
        best_match_uuid = None
        match_count = 0

        for person in person_records:
            if person["uuid"] in claimed_this_call:
                continue
            for family, given in person_name_candidates(person):
                if not family:
                    continue
                if names_match(name_string, family, given):
                    best_match_uuid = person["uuid"]
                    match_count += 1
                    break

        if match_count == 1:
            matches[name_index] = best_match_uuid
            claimed_this_call.add(best_match_uuid)

    return matches, claimed_this_call


def match_authors_to_uuids(authors, session, auth_token, uuid_candidates, base_url):
    """
    Kept for backwards compatibility — matches authors only, no claimed-set sharing.
    """
    matches, _ = match_names_to_uuids(authors, session, auth_token, uuid_candidates, base_url)
    return matches
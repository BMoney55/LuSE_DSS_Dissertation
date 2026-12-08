#!/usr/bin/env python3
"""
Bibliographic Audit Script for Chapters 1 and 2 of the LuSE DSS Dissertation.

Inspects all references in `chapters/ch1_fresh.md` and `ch2_candidate.md` against
`sources/verified_ieee_sources.md`, and queries free public bibliographic APIs:
  - Crossref REST API (DOI lookup + bibliographic search)
  - DOI Handle REST API (definitive existence check for non-Crossref DOIs)
  - DataCite REST API (arXiv, RFCs, technical reports)
  - OpenAlex REST API (DOI lookup + title search)
  - arXiv Atom API (preprint / ML conference papers lacking Crossref DOIs)

Outputs structured JSON audit results for downstream report generation without
modifying any chapter manuscript files.
"""

from __future__ import annotations

import concurrent.futures
import difflib
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

WORKSPACE = Path(__file__).resolve().parent
CH1_PATH = WORKSPACE / "chapters" / "ch1_fresh.md"
CH2_PATH = WORKSPACE / "ch2_candidate.md"
VER_PATH = WORKSPACE / "sources" / "verified_ieee_sources.md"
OUT_JSON = (
    Path(r"C:\Users\jerry\.gemini\antigravity\brain\d4f63a88-0572-40e5-89f3-353904eeacfc\scratch")
    / "audit_results.json"
)

USER_AGENT = (
    "LuSE-DSS-AcademicRefAudit/1.0 "
    "(BSc Cyber Security Dissertation Bibliography Verification; mailto:academic-audit@example.org)"
)


def http_get_json(url: str, timeout: float = 10.0, retries: int = 1) -> tuple[int, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return resp.status, json.loads(raw)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return 404, None
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            return e.code, None
        except Exception:
            if attempt < retries:
                time.sleep(1.0 * (attempt + 1))
                continue
            return 0, None
    return 0, None


def http_get_text(url: str, timeout: float = 10.0) -> tuple[int, str]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception:
        return 0, ""


def norm_str(s: str) -> str:
    s = html.unescape(s or "")
    s = re.sub(r"<[^>]+>", " ", s)
    s = s.lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def title_similarity(a: str, b: str) -> float:
    na, nb = norm_str(a), norm_str(b)
    if not na or not nb:
        return 0.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


def parse_ref_list(raw: str) -> dict[int, str]:
    refs: dict[int, str] = {}
    for line in raw.splitlines():
        m = re.match(r"^\s*(?:\*\s*\*\*\[(\d+)\]\*\*|\[(\d+)\])\s+(.*)$", line.strip())
        if m:
            num = int(m.group(1) or m.group(2))
            refs[num] = m.group(3).strip()
    return refs


def parse_citation_fields(raw_entry: str) -> dict[str, Any]:
    has_verify_tag = "[VERIFY_METADATA]" in raw_entry
    clean = raw_entry.replace("`[VERIFY_METADATA]`", "").replace("[VERIFY_METADATA]", "").strip()

    dois = [m.rstrip(".,;)") for m in re.findall(r"10\.\d{4,9}/[^\s`]+", clean, flags=re.I)]
    isbn_m = re.search(r"ISBN:\s*([0-9X-]+)", clean, flags=re.I)
    isbn = isbn_m.group(1) if isbn_m else None

    # Extract quoted article title or italic book/report title
    q_title_m = re.search(r'"([^"]+)"', clean)
    it_parts = re.findall(r"\*([^*]+)\*", clean)
    if q_title_m:
        cited_title = q_title_m.group(1).strip().rstrip(".,")
        authors_part = clean[: q_title_m.start()].strip().rstrip(",")
        cited_venue = it_parts[0].strip().rstrip(",") if it_parts else ""
        is_book_or_report = False
    elif it_parts:
        cited_title = it_parts[0].strip().rstrip(".,")
        first_star = clean.find("*")
        authors_part = clean[:first_star].strip().rstrip(",")
        cited_venue = ""
        is_book_or_report = True
    else:
        cited_title = clean
        authors_part = ""
        cited_venue = ""
        is_book_or_report = True

    years = re.findall(r"\b(19\d{2}|20\d{2})\b", clean)
    # Prefer year outside DOI/URL
    clean_no_urls = re.sub(r"https?://\S+|10\.\d{4,9}/\S+", "", clean)
    years_clean = re.findall(r"\b(19\d{2}|20\d{2})\b", clean_no_urls)
    cited_year = int(years_clean[-1]) if years_clean else (int(years[0]) if years else None)

    vol_m = re.search(r"\bvol\.\s*([0-9A-Za-z-]+)", clean)
    no_m = re.search(r"\bno\.\s*([0-9A-Za-z–-]+)", clean)
    pp_m = re.search(r"\bpp\.\s*([0-9eA-Za-z–-]+)", clean)
    art_m = re.search(r"\bArt\.\s*no\.\s*([0-9eA-Za-z-]+)", clean)

    return {
        "raw": raw_entry,
        "clean": clean,
        "has_verify_tag": has_verify_tag,
        "authors_str": authors_part,
        "title": cited_title,
        "venue": cited_venue,
        "year": cited_year,
        "vol": vol_m.group(1) if vol_m else None,
        "issue": no_m.group(1) if no_m else None,
        "pages": pp_m.group(1) if pp_m else None,
        "art_no": art_m.group(1) if art_m else None,
        "dois": dois,
        "isbn": isbn,
        "is_book_or_report": is_book_or_report,
    }


def extract_crossref_summary(msg: dict[str, Any]) -> dict[str, Any]:
    titles = msg.get("title") or []
    title = titles[0] if titles else ""
    subtitle = (msg.get("subtitle") or [""])[0]
    if subtitle and subtitle.lower() not in title.lower():
        full_title = f"{title}: {subtitle}"
    else:
        full_title = title

    authors = []
    for a in msg.get("author") or []:
        given = a.get("given", "").strip()
        family = a.get("family", "").strip()
        name = a.get("name", "").strip()
        if family:
            authors.append(f"{given} {family}".strip())
        elif name:
            authors.append(name)

    years = []
    for k in ("published-print", "published-online", "published", "issued"):
        dp = (msg.get(k) or {}).get("date-parts") or []
        if dp and dp[0] and dp[0][0]:
            years.append(int(dp[0][0]))

    containers = msg.get("container-title") or []
    venue = containers[0] if containers else (msg.get("publisher") or "")

    return {
        "source": "Crossref",
        "doi": msg.get("DOI"),
        "title": re.sub(r"\s+", " ", full_title).strip(),
        "short_title": re.sub(r"\s+", " ", title).strip(),
        "authors": authors,
        "year": years[0] if years else None,
        "all_years": sorted(set(years)),
        "venue": re.sub(r"\s+", " ", venue).strip(),
        "volume": msg.get("volume"),
        "issue": msg.get("issue"),
        "page": msg.get("page") or msg.get("article-number"),
        "type": msg.get("type"),
    }


def extract_openalex_summary(work: dict[str, Any]) -> dict[str, Any]:
    authors = []
    for auth in work.get("authorships") or []:
        dn = (auth.get("author") or {}).get("display_name")
        if dn:
            authors.append(dn)
    loc = work.get("primary_location") or {}
    src = loc.get("source") or {}
    biblio = work.get("biblio") or {}
    fp, lp = biblio.get("first_page"), biblio.get("last_page")
    pages = f"{fp}-{lp}" if fp and lp and fp != lp else (fp or None)
    doi_raw = work.get("doi") or ""
    doi = doi_raw.replace("https://doi.org/", "") if doi_raw else None
    return {
        "source": "OpenAlex",
        "doi": doi,
        "title": (work.get("title") or work.get("display_name") or "").strip(),
        "authors": authors,
        "year": work.get("publication_year"),
        "all_years": [work.get("publication_year")] if work.get("publication_year") else [],
        "venue": (src.get("display_name") or "").strip(),
        "volume": biblio.get("volume"),
        "issue": biblio.get("issue"),
        "page": pages,
        "type": work.get("type"),
    }


def extract_datacite_summary(data: dict[str, Any]) -> dict[str, Any]:
    attrs = (data.get("data") or {}).get("attributes") or {}
    titles = attrs.get("titles") or []
    title = titles[0].get("title", "") if titles else ""
    authors = []
    for c in attrs.get("creators") or []:
        gn = c.get("givenName", "").strip()
        fn = c.get("familyName", "").strip()
        nm = c.get("name", "").strip()
        authors.append(f"{gn} {fn}".strip() if fn else nm)
    return {
        "source": "DataCite",
        "doi": attrs.get("doi"),
        "title": re.sub(r"\s+", " ", title).strip(),
        "authors": authors,
        "year": attrs.get("publicationYear"),
        "all_years": [attrs.get("publicationYear")] if attrs.get("publicationYear") else [],
        "venue": (attrs.get("publisher") or "").strip(),
        "volume": None,
        "issue": None,
        "page": None,
        "type": (attrs.get("types") or {}).get("resourceTypeGeneral"),
    }


def query_arxiv(title: str, arxiv_id: str | None = None) -> dict[str, Any] | None:
    if arxiv_id:
        url = f"http://export.arxiv.org/api/query?id_list={urllib.parse.quote(arxiv_id)}"
    else:
        q = urllib.parse.quote(f'ti:"{title}"')
        url = f"http://export.arxiv.org/api/query?search_query={q}&max_results=3"
    code, xml_text = http_get_text(url)
    if code != 200 or not xml_text:
        return None
    try:
        root = ET.fromstring(xml_text)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        best = None
        best_sim = 0.0
        for entry in root.findall("atom:entry", ns):
            etitle = re.sub(r"\s+", " ", (entry.findtext("atom:title", "", ns) or "")).strip()
            sim = 1.0 if arxiv_id else title_similarity(title, etitle)
            if sim > best_sim:
                best_sim = sim
                authors = [
                    (a.findtext("atom:name", "", ns) or "").strip()
                    for a in entry.findall("atom:author", ns)
                ]
                pub = entry.findtext("atom:published", "", ns) or ""
                yr = int(pub[:4]) if len(pub) >= 4 and pub[:4].isdigit() else None
                eid = entry.findtext("atom:id", "", ns) or ""
                best = {
                    "source": "arXiv",
                    "arxiv_id": eid.rsplit("/", 1)[-1],
                    "doi": None,
                    "title": etitle,
                    "authors": authors,
                    "year": yr,
                    "all_years": [yr] if yr else [],
                    "venue": "arXiv",
                    "title_sim": round(sim, 3),
                }
        if best and best.get("title_sim", 0) >= 0.75:
            return best
    except Exception:
        return None
    return None


def check_doi_handle(doi: str) -> dict[str, Any]:
    url = f"https://doi.org/api/handles/{urllib.parse.quote(doi)}"
    code, data = http_get_json(url)
    if code == 200 and isinstance(data, dict) and data.get("responseCode") == 1:
        target = None
        for v in data.get("values") or []:
            if v.get("type") == "URL":
                target = (v.get("data") or {}).get("value")
                break
        return {"resolves": True, "target_url": target}
    return {"resolves": False, "http_code": code, "response_code": (data or {}).get("responseCode") if isinstance(data, dict) else None}


def audit_single_reference(ref_id: int, parsed: dict[str, Any], meta_flags: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {
        "id": ref_id,
        "parsed": parsed,
        "meta_flags": meta_flags,
        "doi_checks": [],
        "search_matches": [],
        "canonical": None,
    }

    # 1. Direct DOI checks
    for doi in parsed["dois"]:
        doi_entry: dict[str, Any] = {"doi": doi}
        cr_url = f"https://api.crossref.org/works/{urllib.parse.quote(doi)}"
        cr_code, cr_json = http_get_json(cr_url)
        if cr_code == 200 and cr_json and "message" in cr_json:
            summary = extract_crossref_summary(cr_json["message"])
            summary["title_sim"] = round(
                max(
                    title_similarity(parsed["title"], summary["title"]),
                    title_similarity(parsed["title"], summary.get("short_title", "")),
                ),
                3,
            )
            doi_entry["status"] = "resolved_crossref"
            doi_entry["record"] = summary
            if result["canonical"] is None:
                result["canonical"] = summary
        else:
            # Check DataCite, OpenAlex, and DOI Handle system
            dc_url = f"https://api.datacite.org/dois/{urllib.parse.quote(doi)}"
            dc_code, dc_json = http_get_json(dc_url)
            if dc_code == 200 and dc_json and "data" in dc_json:
                summary = extract_datacite_summary(dc_json)
                summary["title_sim"] = round(title_similarity(parsed["title"], summary["title"]), 3)
                doi_entry["status"] = "resolved_datacite"
                doi_entry["record"] = summary
                if result["canonical"] is None:
                    result["canonical"] = summary
            else:
                oa_url = f"https://api.openalex.org/works/https://doi.org/{urllib.parse.quote(doi)}"
                oa_code, oa_json = http_get_json(oa_url)
                if oa_code == 200 and oa_json and oa_json.get("id"):
                    summary = extract_openalex_summary(oa_json)
                    summary["title_sim"] = round(title_similarity(parsed["title"], summary["title"]), 3)
                    doi_entry["status"] = "resolved_openalex"
                    doi_entry["record"] = summary
                    if result["canonical"] is None:
                        result["canonical"] = summary
                else:
                    handle_info = check_doi_handle(doi)
                    doi_entry["handle"] = handle_info
                    doi_entry["status"] = "resolved_handle_only" if handle_info["resolves"] else "dead_doi"

        # If arXiv DOI, also fetch arXiv metadata
        ax_m = re.search(r"arxiv\.(\d{4}\.\d{4,5})", doi, flags=re.I)
        if ax_m:
            ax_rec = query_arxiv(parsed["title"], arxiv_id=ax_m.group(1))
            if ax_rec:
                doi_entry["arxiv_record"] = ax_rec

        result["doi_checks"].append(doi_entry)

    # 2. Bibliographic search on Crossref + OpenAlex + arXiv if no canonical record or low similarity or dead DOI
    need_search = (
        result["canonical"] is None
        or result["canonical"].get("title_sim", 0.0) < 0.80
        or any(d["status"] == "dead_doi" for d in result["doi_checks"])
    )
    if need_search and parsed["title"]:
        first_surname = ""
        surnames = re.findall(r"([A-ZÀ-Ý][a-zà-ÿ'-]+)", parsed["authors_str"])
        if surnames:
            first_surname = surnames[0]

        # Crossref bibliographic search
        q_str = f'{parsed["title"]} {first_surname}'.strip()
        cr_s_url = f"https://api.crossref.org/works?query.bibliographic={urllib.parse.quote(q_str)}&rows=3"
        cr_s_code, cr_s_json = http_get_json(cr_s_url)
        if cr_s_code == 200 and cr_s_json:
            items = (cr_s_json.get("message") or {}).get("items") or []
            for it in items:
                summ = extract_crossref_summary(it)
                sim = max(
                    title_similarity(parsed["title"], summ["title"]),
                    title_similarity(parsed["title"], summ.get("short_title", "")),
                )
                summ["title_sim"] = round(sim, 3)
                if sim >= 0.60:
                    result["search_matches"].append(summ)

        # OpenAlex search
        oa_s_url = f"https://api.openalex.org/works?search={urllib.parse.quote(parsed['title'])}&per-page=3"
        oa_s_code, oa_s_json = http_get_json(oa_s_url)
        if oa_s_code == 200 and oa_s_json:
            for w in oa_s_json.get("results") or []:
                summ = extract_openalex_summary(w)
                sim = title_similarity(parsed["title"], summ["title"])
                summ["title_sim"] = round(sim, 3)
                if sim >= 0.60:
                    result["search_matches"].append(summ)

        # arXiv search (for ML/CS/XAI papers)
        ax_s = query_arxiv(parsed["title"])
        if ax_s:
            result["search_matches"].append(ax_s)

        if result["canonical"] is None and result["search_matches"]:
            def _match_score(sm: dict[str, Any]) -> tuple[int, int, float]:
                yrs = sm.get("all_years") or ([sm["year"]] if sm.get("year") else [])
                yr_ok = 1 if (parsed["year"] and parsed["year"] in yrs) else 0
                auth_ok = 1 if (first_surname and any(first_surname.lower() in a.lower() for a in (sm.get("authors") or []))) else 0
                return (yr_ok, auth_ok, sm.get("title_sim", 0.0))

            best_sm = max(result["search_matches"], key=_match_score)
            yrs_best = best_sm.get("all_years") or ([best_sm["year"]] if best_sm.get("year") else [])
            yr_close = (not parsed["year"]) or (not yrs_best) or any(abs(parsed["year"] - y) <= 1 for y in yrs_best)
            if best_sm.get("title_sim", 0.0) >= 0.90 and yr_close:
                result["canonical"] = best_sm

    return result


def extract_claims_in_ch2(ch2_body: str, max_id: int) -> dict[int, list[dict[str, Any]]]:
    claims: dict[int, list[dict[str, Any]]] = {i: [] for i in range(1, max_id + 1)}
    for line_no, line in enumerate(ch2_body.splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("|"):
            for m in re.finditer(r"\[(\d+)\]", stripped):
                cid = int(m.group(1))
                if cid in claims:
                    claims[cid].append({"line": line_no, "type": "table", "text": stripped})
        else:
            # Split into sentences while preserving abbreviations reasonably
            sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9*(\[`])", stripped)
            for sent in sentences:
                found = {int(m.group(1)) for m in re.finditer(r"\[(\d+)\]", sent)}
                for cid in found:
                    if cid in claims:
                        claims[cid].append({"line": line_no, "type": "prose", "text": sent.strip()})
    return claims


def main() -> None:
    ch1_text = CH1_PATH.read_text(encoding="utf-8")
    ch2_text = CH2_PATH.read_text(encoding="utf-8")
    ver_text = VER_PATH.read_text(encoding="utf-8")

    ch1_body, ch1_refs_raw = ch1_text.split("## References", 1)
    ch2_body, ch2_refs_raw = ch2_text.split("## References", 1)
    ver_master_part = ver_text.split("### Verified IEEE Reference Master List", 1)[1]

    ch1_refs = parse_ref_list(ch1_refs_raw)
    ch2_refs = parse_ref_list(ch2_refs_raw)
    ver_refs = parse_ref_list(ver_master_part)

    # Map verified master list by DOI and normalized title
    ver_by_doi: dict[str, tuple[int, str]] = {}
    ver_by_title: dict[str, tuple[int, str]] = {}
    for vnum, vstr in ver_refs.items():
        vp = parse_citation_fields(vstr)
        for d in vp["dois"]:
            ver_by_doi[d.lower()] = (vnum, vstr)
        if vp["title"]:
            ver_by_title[norm_str(vp["title"])] = (vnum, vstr)

    # Inline [VERIFY_METADATA] citations in ch2 body
    inline_verify_ids: set[int] = set()
    for line in ch2_body.splitlines():
        for m in re.finditer(r"((?:\[\d+\](?:,\s*)?)+)\s*`?\[VERIFY_METADATA\]`?", line):
            for n_m in re.finditer(r"\[(\d+)\]", m.group(1)):
                inline_verify_ids.add(int(n_m.group(1)))

    claims_map = extract_claims_in_ch2(ch2_body, max(ch2_refs))

    tasks = []
    for ref_id in sorted(ch2_refs):
        parsed = parse_citation_fields(ch2_refs[ref_id])
        matched_v = None
        for d in parsed["dois"]:
            if d.lower() in ver_by_doi:
                matched_v = ver_by_doi[d.lower()]
                break
        if not matched_v and norm_str(parsed["title"]) in ver_by_title:
            matched_v = ver_by_title[norm_str(parsed["title"])]

        in_master = matched_v is not None
        master_num = matched_v[0] if matched_v else None
        master_str = matched_v[1] if matched_v else None
        ch1_raw = ch1_refs.get(ref_id)

        meta_flags = {
            "in_verified_master_list": in_master,
            "verified_master_num": master_num,
            "verified_master_str": master_str,
            "differs_from_master_str": bool(in_master and parsed["clean"] != master_str.strip()),
            "has_ref_verify_tag": parsed["has_verify_tag"],
            "has_inline_verify_tag": ref_id in inline_verify_ids,
            "in_ch1": ref_id in ch1_refs,
            "ch1_raw": ch1_raw,
            "ch1_is_pending": bool(ch1_raw and "[PENDING]" in ch1_raw),
        }
        tasks.append((ref_id, parsed, meta_flags))

    print(
        f"Auditing {len(tasks)} references across Crossref, DataCite, OpenAlex, arXiv, and DOI Handle APIs...",
        flush=True,
    )
    probe_code, _ = http_get_json("https://api.crossref.org/works/10.1145/2939672.2939785", timeout=5.0, retries=0)
    if probe_code == 0:
        raise SystemExit("ERROR: Network unreachable (Crossref API probe failed).")
    t0 = time.time()
    results_by_id: dict[int, dict[str, Any]] = {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        future_map = {
            pool.submit(audit_single_reference, rid, parsed, mflags): rid
            for rid, parsed, mflags in tasks
        }
        done_count = 0
        for fut in concurrent.futures.as_completed(future_map):
            rid = future_map[fut]
            res = fut.result()
            res["ch2_claims"] = claims_map.get(rid, [])
            results_by_id[rid] = res
            done_count += 1
            if done_count % 20 == 0 or done_count == len(tasks):
                print(f"  Completed {done_count}/{len(tasks)} ({time.time() - t0:.1f}s)", flush=True)

    ordered = [results_by_id[k] for k in sorted(results_by_id)]
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(ordered, indent=2, ensure_ascii=False), encoding="utf-8")

    # Quick console summary
    dead_dois = [r["id"] for r in ordered if any(d["status"] == "dead_doi" for d in r["doi_checks"])]
    resolved = [r["id"] for r in ordered if r["canonical"] is not None]
    unresolved = [r["id"] for r in ordered if r["canonical"] is None]
    print(f"\nDone in {time.time() - t0:.1f}s. Saved full audit JSON to: {OUT_JSON}")
    print(f"Canonical metadata matched: {len(resolved)}/{len(ordered)}")
    print(f"Dead DOIs detected ({len(dead_dois)}): {dead_dois}")
    print(f"No API canonical match ({len(unresolved)}): {unresolved}")


if __name__ == "__main__":
    main()

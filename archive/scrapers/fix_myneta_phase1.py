#!/usr/bin/env python3
"""Phase 1: Clean & deduplicate politicians in news.db.

1. Fix name format issues (trailing dots, double spaces, commas, "Winner")
2. Merge duplicate politicians (same person, multiple DB entries)
3. Standardize canonical names
"""

import sqlite3
import re
import json
import os
from datetime import datetime

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
LOG_PATH = "/home/shuvam/codes/indian_news/data/logs/myneta_fix_unmatched.log"
PROGRESS_PATH = "/home/shuvam/codes/indian_news/data/myneta_fix_progress.json"

os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)


def log(msg):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"{ts} {msg}"
    print(line)
    with open(LOG_PATH, "a") as f:
        f.write(line + "\n")


def clean_name(name):
    if not name:
        return name
    original = name
    name = name.strip()
    # Remove trailing dots/periods
    name = re.sub(r'\.+$', '', name)
    # Remove trailing commas
    name = re.sub(r',+$', '', name)
    # Remove "Winner" suffix/prefix (whole word only)
    name = re.sub(r'\bWinner\b', '', name, flags=re.IGNORECASE)
    # Collapse multiple spaces
    name = re.sub(r'\s{2,}', ' ', name)
    # Normalize dots in middle names: "K.V." -> "K.V.", "K. V." -> "K.V."
    name = re.sub(r'\.\s+', '. ', name)
    name = re.sub(r'\s+\.', '.', name)
    name = name.strip()
    if name != original:
        log(f"  Cleaned name: '{original}' -> '{name}'")
    return name


def make_canonical(name):
    if not name:
        return ""
    name = name.strip().lower()
    name = name.replace("(", "").replace(")", "").replace(",", "").replace(".", "")
    parts = name.split()
    # Remove common prefixes for canonical
    prefixes = {'adv', 'prof', 'dr', 'shri', 'smt', 'mr', 'sri'}
    parts = [p for p in parts if p not in prefixes]
    if not parts:
        parts = name.split()
    return " ".join(sorted(set(parts), key=parts.index))


def phase1_clean_names(conn):
    log("\n=== Phase 1a: Fix Name Formats ===")
    cursor = conn.cursor()
    
    # Find names with issues
    issues = {
        'trailing_dot': "name LIKE '%.'",
        'trailing_comma': "name LIKE '%,'",
        'double_space': "name LIKE '%  %'",
        'contains_winner': "name LIKE '%Winner%'",
    }
    
    for issue, condition in issues.items():
        rows = cursor.execute(f"SELECT politician_id, name FROM politicians WHERE {condition}").fetchall()
        log(f"  {issue}: {len(rows)} affected")
        
        for pid, name in rows:
            cleaned = clean_name(name)
            if cleaned != name:
                cursor.execute("UPDATE politicians SET name=? WHERE politician_id=?", (cleaned, pid))
    
    conn.commit()
    log(f"  Name cleanup complete")


def get_merge_groups(conn):
    """Find duplicate politicians that should be merged.
    
    Strategy: Group by canonical_name, then within same canonical_name,
    merge those that are the same person (same name, or same party+similar constituency).
    """
    cursor = conn.cursor()
    
    # Get all duplicate canonical names
    dup_canonicals = cursor.execute("""
        SELECT canonical_name, COUNT(*) as cnt 
        FROM politicians 
        WHERE canonical_name IS NOT NULL AND canonical_name != ''
        GROUP BY canonical_name 
        HAVING cnt > 1
        ORDER BY cnt DESC
    """).fetchall()
    
    log(f"\n=== Phase 1b: Find Duplicate Groups ===")
    log(f"  {len(dup_canonicals)} canonical groups with duplicates")
    
    merge_groups = []  # [(survivor_pid, [dup_pids]), ...]
    
    for canonical, cnt in dup_canonicals:
        rows = cursor.execute("""
            SELECT politician_id, name, party, position, constituency, state, term_start
            FROM politicians 
            WHERE canonical_name = ?
            ORDER BY politician_id
        """, (canonical,)).fetchall()
        
        if len(rows) <= 1:
            continue
        
        # Strategy: merge rows where name matches exactly (different party/position/constituency)
        # into the first occurrence
        name_groups = {}
        for r in rows:
            pid, name, party, pos, const, state, term = r
            name_clean = name.strip().upper() if name else ""
            key = name_clean  # Group by exact name
            if key not in name_groups:
                name_groups[key] = []
            name_groups[key].append(r)
        
        for name_key, group in name_groups.items():
            if len(group) <= 1:
                continue
            # First entry is survivor, rest are duplicates
            survivor = group[0]
            dups = group[1:]
            dup_pids = [d[0] for d in dups]
            merge_groups.append((survivor[0], dup_pids, survivor[1], dups))
    
    log(f"  {len(merge_groups)} merge groups identified")
    for sg, dpids, sname, dups in merge_groups[:10]:
        log(f"    Merge {dpids} into {sg} ({sname})")
    
    return merge_groups


def phase1_deduplicate(conn):
    """Merge duplicate politicians: reassign FK references, delete dups."""
    cursor = conn.cursor()
    
    merge_groups = get_merge_groups(conn)
    
    if not merge_groups:
        log("  No duplicates to merge")
        return 0
    
    log(f"\n=== Phase 1c: Merge Duplicates ===")
    
    merged_count = 0
    for survivor_pid, dup_pids, sname, dups_info in merge_groups:
        # Log merge
        dup_details = [(d[0], d[1], d[3]) for d in dups_info]
        log(f"  Merging PIDs {dup_pids} -> {survivor_pid} ({sname})")
        
        for dup_pid in dup_pids:
            # Check for conflicting cases - delete dup cases that would violate UNIQUE
            conflicts = cursor.execute("""
                SELECT pc.case_id, pc.case_number, pc.court
                FROM politician_cases pc
                WHERE pc.politician_id = ?
                AND EXISTS (
                    SELECT 1 FROM politician_cases pc2
                    WHERE pc2.politician_id = ?
                    AND pc2.case_number = pc.case_number
                    AND pc2.court = pc.court
                )
            """, (dup_pid, survivor_pid)).fetchall()
            
            for cid, cn, court in conflicts:
                log(f"    Removing conflicting case {cid} ({cn}, {court}) from dup PID {dup_pid}")
                cursor.execute("DELETE FROM politician_cases WHERE case_id = ?", (cid,))
            
            # Update politician_cases
            cursor.execute("""
                UPDATE politician_cases SET politician_id = ?
                WHERE politician_id = ?
            """, (survivor_pid, dup_pid))
            
            # Update politician_properties
            cursor.execute("""
                UPDATE politician_properties SET politician_id = ?
                WHERE politician_id = ?
            """, (survivor_pid, dup_pid))
            
            # Update election_results (handle unique constraint)
            dup_results = cursor.execute("""
                SELECT result_id, election_type, election_year, constituency
                FROM election_results WHERE politician_id = ?
            """, (dup_pid,)).fetchall()
            for rid, etype, eyear, const in dup_results:
                existing = cursor.execute("""
                    SELECT result_id FROM election_results
                    WHERE politician_id = ? AND election_type = ? AND election_year = ? AND constituency = ?
                """, (survivor_pid, etype, eyear, const)).fetchone()
                if existing:
                    cursor.execute("DELETE FROM election_results WHERE result_id = ?", (rid,))
                else:
                    cursor.execute("UPDATE election_results SET politician_id = ? WHERE result_id = ?", (survivor_pid, rid))
            
            # Update article_politicians
            cursor.execute("""
                UPDATE OR IGNORE article_politicians SET politician_id = ?
                WHERE politician_id = ?
            """, (survivor_pid, dup_pid))
            
            # Delete the duplicate politician
            cursor.execute("DELETE FROM politicians WHERE politician_id = ?", (dup_pid,))
            merged_count += 1
        
        conn.commit()
    
    log(f"  Merged {merged_count} duplicate politicians into {len(merge_groups)} survivors")
    return merged_count


def phase1_update_canonical(conn):
    """Regenerate canonical names for all politicians."""
    cursor = conn.cursor()
    
    log(f"\n=== Phase 1d: Update Canonical Names ===")
    
    rows = cursor.execute("SELECT politician_id, name FROM politicians").fetchall()
    updated = 0
    for pid, name in rows:
        canonical = make_canonical(name)
        cursor.execute("UPDATE politicians SET canonical_name=? WHERE politician_id=?", (canonical, pid))
        updated += 1
    
    conn.commit()
    log(f"  Updated canonical names for {updated} politicians")


def save_progress(stats):
    with open(PROGRESS_PATH, "w") as f:
        json.dump(stats, f, indent=2)


def main():
    log("=" * 60)
    log("PHASE 1: CLEAN & DEDUPLICATE POLITICIANS")
    log("=" * 60)
    
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=OFF")
    
    try:
        # Phase 1a: Fix name formats
        phase1_clean_names(conn)
        
        # Phase 1b/c: Deduplicate
        merged = phase1_deduplicate(conn)
        
        # Phase 1d: Update canonical names
        phase1_update_canonical(conn)
        
        # Final counts
        cursor = conn.cursor()
        total_pols = cursor.execute("SELECT COUNT(*) FROM politicians").fetchone()[0]
        total_cases = cursor.execute("SELECT COUNT(*) FROM politician_cases").fetchone()[0]
        placeholder = cursor.execute("""
            SELECT COUNT(*) FROM politician_cases 
            WHERE ipc_sections IS NULL OR ipc_sections = ''
        """).fetchone()[0]
        no_case_pols = cursor.execute("""
            SELECT COUNT(*) FROM politicians p 
            LEFT JOIN politician_cases pc ON p.politician_id=pc.politician_id 
            WHERE pc.case_id IS NULL
        """).fetchone()[0]
        dup_canon = cursor.execute("""
            SELECT COUNT(*) FROM (
                SELECT canonical_name FROM politicians 
                GROUP BY canonical_name HAVING COUNT(*) > 1
            )
        """).fetchone()[0]
        
        stats = {
            "phase1_complete": True,
            "timestamp": datetime.now().isoformat(),
            "total_politicians": total_pols,
            "total_cases": total_cases,
            "placeholder_cases": placeholder,
            "politicians_no_cases": no_case_pols,
            "remaining_dup_groups": dup_canon,
            "merged_count": merged,
        }
        
        log(f"\n=== Phase 1 Complete ===")
        log(f"  Total politicians: {total_pols}")
        log(f"  Total cases: {total_cases}")
        log(f"  Placeholder cases (no IPC): {placeholder}")
        log(f"  Politicians with no cases: {no_case_pols}")
        log(f"  Remaining duplicate groups: {dup_canon}")
        
        save_progress(stats)
        
    finally:
        conn.close()


if __name__ == "__main__":
    main()

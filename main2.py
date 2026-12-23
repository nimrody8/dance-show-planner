import streamlit as st
import streamlit.components.v1 as components
import numpy as np
import pandas as pd
import io
import json
import time
import random
import html
import hashlib
import math
import os
import re
import tempfile
import traceback
import unicodedata
from collections import defaultdict

# =====================================================================
# הגדרות עמוד ועיצוב (RTL לעברית)
# =====================================================================
st.set_page_config(page_title="מנהל סדר הופעות - אולפן למחול", layout="wide", initial_sidebar_state="expanded")

st.markdown("""
<style>
html, body, [class*="css"] { direction: rtl; text-align: right; }
.block-container { max-width: 100% !important; padding-left: 2rem; padding-right: 2rem; }
section[data-testid="stSidebar"] { direction: rtl; text-align: right; }
h1, h2, h3, h4, h5, h6, p, label, span { direction: rtl !important; text-align: right !important; }
div[data-baseweb="select"] { direction: rtl; text-align: right; }
div[data-baseweb="select"] ul { max-height: 380px !important; }
input { direction: rtl; text-align: right; }
button { direction: rtl; text-align: right; }
thead tr th, tbody tr td { text-align: right !important; }
pre, code { direction: rtl !important; text-align: right !important; }
div[style*="overflow-x"] { direction: rtl; }
div[data-testid="stDialog"] div[role="dialog"] { width: 75vw !important; max-width: 850px !important; }
.sidebar-tag {
    display: inline-block; background-color: #ffeef0; color: #d1345b; border: 1px solid #fbc2cc;
    padding: 4px 10px; border-radius: 12px; margin: 3px; font-size: 13px; font-weight: bold;
}
.order-box {
    overflow-x: auto; white-space: nowrap; border: 1px solid #ddd; padding: 8px;
    border-radius: 6px; background-color: #f6f8fa; font-family: monospace;
}
</style>
""", unsafe_allow_html=True)

REQUIRED_COLS = ['שם תלמידה', 'שם משפחה', 'גיל', 'קבוצה']
OPTIONAL_COLS = {'שם משפחה', 'גיל'}  # אפשר לעבוד גם בלעדיהן
# שמות נפוצים לכל עמודה - משמשים רק לניחוש ראשוני בחלון התאמת העמודות
COL_SYNONYMS = {
    'שם תלמידה': ['שם פרטי', 'שם התלמידה', 'תלמידה', 'שם רקדנית', 'רקדנית', 'שם מלא', 'שם',
                  'first name', 'firstname', 'student', 'full name', 'name'],
    'שם משפחה': ['משפחה', 'last name', 'lastname', 'surname', 'family name'],
    'גיל': ['גיל תלמידה', 'גיל התלמידה', 'age'],
    'קבוצה': ['שם קבוצה', 'שם הקבוצה', 'ריקוד', 'שם ריקוד', 'שם הריקוד', 'כיתה', 'להקה',
              'group', 'dance', 'class'],
}
GAP_RANGE, MAX_SOL_RANGE, TIME_RANGE = (1, 5), (1, 500), (3, 300)
ARROW = " ⬅️ "


# =====================================================================
# לוגיקה (פונקציות טהורות - בלי Streamlit, כדי שאפשר לבדוק אותן)
# =====================================================================
def clean_text(value):
    """ממיר ערך מתא באקסל לטקסט נקי. תא ריק -> מחרוזת ריקה, 3.0 -> '3'."""
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


_CHAR_MAP = str.maketrans({
    "׳": "'", "’": "'", "‘": "'", "`": "'", "´": "'",
    "״": '"', "”": '"', "“": '"', "„": '"',
    "־": "-", "–": "-", "—": "-", "‐": "-", "‑": "-",
})


def norm_name(value):
    """מאחד כתיבים של אותו שם: רווחים כפולים, תווים נסתרים, וסוגי גרש / גרשיים / מקף."""
    text = unicodedata.normalize("NFKC", clean_text(value).translate(_CHAR_MAP))
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    text = re.sub(r"\s*-\s*", "-", text)
    return re.sub(r"\s+", " ", text).strip()


def one_edit_apart(a, b):
    """האם מספיק שינוי אחד (הוספה, מחיקה, החלפה, או היפוך של שתי אותיות סמוכות) כדי לעבור מ-a ל-b."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    if len(a) == len(b):
        return a[i + 1:] == b[i + 1:] or (a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:])
    return a[i + 1:] == b[i:] if len(a) > len(b) else a[i:] == b[i + 1:]


def find_similar_names(names):
    """זוגות שמות שאולי שייכים לאותה תלמידה. מחזיר רשימת (שם, שם, סיבה)."""
    info = [(name, re.sub(r"[\s\-'\".]", "", name).lower(), sorted(re.split(r"[\s\-]+", name.lower())))
            for name in sorted(names)]
    pairs = []
    for i, (n1, k1, t1) in enumerate(info):
        for n2, k2, t2 in info[i + 1:]:
            if k1 == k2:
                pairs.append((n1, n2, "הבדל רק ברווח, מקף או גרש"))
            elif t1 == t2:
                pairs.append((n1, n2, "אותן מילים בסדר אחר"))
            elif min(len(k1), len(k2)) >= 5 and one_edit_apart(k1, k2):
                pairs.append((n1, n2, "הבדל של אות אחת"))
    return pairs


def guess_mapping(columns):
    """מחזיר (התאמה {שדה: עמודה או None}, האם כל השמות תואמים בדיוק)."""
    by_norm = {}
    for c in columns:
        by_norm.setdefault(norm_name(c).lower(), c)
    mapping = {f: by_norm.get(f) for f in REQUIRED_COLS}
    exact = all(mapping.values())
    used = {c for c in mapping.values() if c}
    for field in REQUIRED_COLS:
        for syn in COL_SYNONYMS[field]:
            if mapping[field]:
                break
            col = by_norm.get(syn)
            if col and col not in used:
                mapping[field] = col
                used.add(col)
    return mapping, exact


def mapping_errors(mapping):
    errors = [f"חובה לבחור עמודה עבור '{f}'." for f in REQUIRED_COLS
              if f not in OPTIONAL_COLS and not mapping.get(f)]
    owner = {}
    for f in REQUIRED_COLS:
        col = mapping.get(f)
        if col and col in owner:
            errors.append(f"העמודה '{col}' נבחרה גם ל-'{owner[col]}' וגם ל-'{f}'.")
        elif col:
            owner[col] = f
    return errors


def apply_mapping(df, mapping):
    return pd.DataFrame({f: (df[mapping[f]] if mapping.get(f) else pd.Series("", index=df.index))
                         for f in REQUIRED_COLS})


def read_table(file_bytes, filename):
    """קורא XLSX או CSV. ב-CSV מזהה לבד קידוד עברי ותו מפריד."""
    if filename.lower().endswith(".csv"):
        text = None
        for enc in ("utf-8-sig", "utf-16", "cp1255") if file_bytes[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1255"):
            try:
                text = file_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise ValueError("לא זוהה קידוד הקובץ. שמרו אותו מחדש כ-CSV UTF-8.")
        header = next((line for line in text.splitlines() if line.strip()), "")
        sep = max(",;\t", key=header.count)
        df = pd.read_csv(io.StringIO(text), sep=sep, dtype=str)
    else:
        df = pd.read_excel(io.BytesIO(file_bytes))
    df.columns = [str(c).strip() for c in df.columns]
    if df.columns.duplicated().any():
        counts, cols = defaultdict(int), []
        for c in df.columns:
            counts[c] += 1
            cols.append(c if counts[c] == 1 else f"{c} ({counts[c]})")
        df.columns = cols
    return df


def build_roster(df):
    """בונה: רקדניות לכל קבוצה, מטריצת התנגשויות, רשימת אזהרות, טבלת שמות דומים, וגיל ממוצע לקבוצה."""
    warnings = []
    group_students = defaultdict(set)
    student_ages = defaultdict(set)
    student_groups = defaultdict(set)
    numeric_ages = defaultdict(set)
    repeated = set()
    skipped = 0
    for _, row in df.iterrows():
        first = norm_name(row['שם תלמידה'])
        last = norm_name(row['שם משפחה'])
        group = norm_name(row['קבוצה'])
        if not first or not group:
            skipped += 1
            continue
        student = f"{first} {last}".strip()
        if student in group_students[group]:
            repeated.add(f"{student} ({group})")
        group_students[group].add(student)
        student_groups[student].add(group)
        age = clean_text(row['גיל'])
        if age:
            student_ages[student].add(age)
            number = re.search(r"\d+(?:\.\d+)?", age)
            if number and 1 <= float(number.group()) < 100:
                numeric_ages[student].add(float(number.group()))

    if skipped:
        warnings.append(f"{skipped} שורות בקובץ דולגו כי חסר בהן שם תלמידה או קבוצה.")

    same_name = sorted(s for s, ages in student_ages.items() if len(ages) > 1)
    if same_name:
        warnings.append(
            "לשמות הבאים יש בקובץ יותר מגיל אחד, ייתכן שאלו שתי תלמידות שונות עם אותו שם: "
            + ", ".join(same_name)
            + ". המערכת מתייחסת אליהן כתלמידה אחת, ולכן ייתכנו התנגשויות מיותרות. "
              "אם אלו תלמידות שונות, הוסיפו להן הבחנה בשם המשפחה בקובץ."
        )
    if repeated:
        warnings.append(
            "השמות הבאים מופיעים יותר מפעם אחת באותה קבוצה - שורה כפולה, או שתי תלמידות עם אותו שם: "
            + ", ".join(sorted(repeated)) + ". המערכת מתייחסת אליהן כתלמידה אחת."
        )

    def describe(s):
        return ", ".join(sorted(student_groups[s]))

    similar = [{"שם 1": a, "קבוצות של שם 1": describe(a), "שם 2": b, "קבוצות של שם 2": describe(b), "למה": why}
               for a, b, why in find_similar_names(student_groups)]

    group_ages = {}  # גיל ממוצע לכל קבוצה (רק לפי תלמידות שיש להן גיל)
    for g, students in group_students.items():
        ages = [sum(numeric_ages[s]) / len(numeric_ages[s]) for s in students if s in numeric_ages]
        if ages:
            group_ages[g] = round(sum(ages) / len(ages), 1)

    groups = list(group_students.keys())
    conflicts = {g: set() for g in groups}
    for i, g1 in enumerate(groups):
        for g2 in groups[i + 1:]:
            if group_students[g1] & group_students[g2]:
                conflicts[g1].add(g2)
                conflicts[g2].add(g1)
    return {g: set(s) for g, s in group_students.items()}, conflicts, warnings, similar, group_ages


LEVELS = ["חובה", "המלצה", "התעלם"]
MUST, PREFER, IGNORE = LEVELS
RULE_LABELS = {
    'rest': "מנוחה בין ריקודים", 'age': "סדר לפי גיל", 'young': "הקטנות עולות מוקדם",
    'starts': "קבוצות פתיחה", 'ends': "קבוצות סיום",
    'style': "לא אותו סגנון ברצף", 'size': "לא שתי קבוצות גדולות ברצף",
}
AGE_DIRECTIONS = ["מהצעירות לבוגרות", "מהבוגרות לצעירות"]


def make_rules(active, conflicts, group_students, group_ages, cfg, fixed):
    """
    הופך את ההגדרות מהמסך לשתי קבוצות כללים באותו מבנה: hard (חובה) ו-soft (המלצות).
    מחזיר (hard, soft, הערות למשתמש).
    """
    active_set, n, notes = set(active), len(active), []
    base = {
        'conflicts': {g: conflicts[g] & active_set for g in active},
        'shared': {g: {h: len(group_students[g] & group_students[h]) for h in conflicts[g] & active_set} for g in active},
        'ages': {g: group_ages[g] for g in active if g in group_ages},
    }

    def empty():
        return dict(base, gap=0, starts=set(), ends=set(), adj={}, age=None, latest={}, fixed={})

    hard, soft = empty(), empty()
    hard['fixed'] = dict(fixed)

    def target(rule):
        return {MUST: hard, PREFER: soft}.get(cfg['levels'].get(rule))

    if target('rest') is not None:
        target('rest')['gap'] = int(cfg['gap'])
    for rule in ('starts', 'ends'):
        if target(rule) is not None:
            target(rule)[rule] = set(cfg[rule]) & active_set

    missing_age = [g for g in active if g not in base['ages']]
    if (target('age') is not None or target('young') is not None) and missing_age:
        notes.append("אין גילאים בקובץ, ולכן כללי הגיל לא פועלים." if len(missing_age) == n else
                     "לקבוצות הבאות אין גיל בקובץ, וכללי הגיל לא חלים עליהן: " + ", ".join(missing_age))
    if target('age') is not None:
        target('age')['age'] = (1 if cfg['age_dir'] == AGE_DIRECTIONS[0] else -1, float(cfg['age_tol']))
    if target('young') is not None:
        last = max(1, -(-n * int(cfg['young_pct']) // 100)) - 1  # מיקום 0-based אחרון שמותר
        target('young')['latest'] = {g: last for g, a in base['ages'].items() if a <= cfg['young_age']}

    if target('style') is not None:
        adj = {g: set() for g in active}
        for word in style_words(cfg['styles']):
            same = {g for g in active if word in g.lower()}
            for g in same:
                adj[g] |= same - {g}
        target('style')['adj']['style'] = adj
    if target('size') is not None:
        big = {g for g in active if len(group_students[g]) >= cfg['big_size']}
        target('size')['adj']['size'] = {g: (big - {g} if g in big else set()) for g in active}
    return hard, soft, notes


def style_words(text):
    return [w for w in (norm_name(x).lower() for x in str(text or "").split(",")) if w]


def pair_reason(g1, p1, g2, p2, rules):
    """למה אסור ש-g1 יהיה במקום p1 ו-g2 במקום p2 (p1 < p2). None = מותר."""
    dist = p2 - p1
    if dist <= rules['gap'] and g2 in rules['conflicts'].get(g1, ()):
        between = "הם צמודים" if dist == 1 else (
            "יש ביניהם רק ריקוד אחד" if dist == 2 else f"יש ביניהם רק {dist - 1} ריקודים")
        return f"'{g1}' (מקום {p1 + 1}) ו-'{g2}' (מקום {p2 + 1}) חולקות רקדניות, ו{between}"
    if dist == 1:
        if g2 in rules['adj'].get('style', {}).get(g1, ()):
            return f"'{g1}' ו-'{g2}' הן מאותו סגנון, והן צמודות (מקומות {p1 + 1}-{p2 + 1})"
        if g2 in rules['adj'].get('size', {}).get(g1, ()):
            return f"'{g1}' ו-'{g2}' הן קבוצות גדולות, והן צמודות (מקומות {p1 + 1}-{p2 + 1})"
    if age_excess(g1, g2, rules) > 0:
        ages = rules['ages']
        return (f"סדר הגילאים: '{g1}' (גיל ממוצע {ages[g1]:g}, מקום {p1 + 1}) "
                f"לפני '{g2}' (גיל ממוצע {ages[g2]:g}, מקום {p2 + 1})")
    return None


def age_excess(g1, g2, rules):
    """בכמה שנים, מעבר לסטייה המותרת, הסדר g1 ואז g2 הפוך מסדר הגילאים."""
    ages = rules['ages']
    if not rules['age'] or g1 not in ages or g2 not in ages:
        return 0
    direction, tol = rules['age']
    return max(0, round(direction * (ages[g1] - ages[g2]) - tol, 6))


def check_settings(active, group_students, hard, fixed_list):
    """
    בודק סתירות באילוצי החובה לפני חיפוש. fixed_list = רשימת (קבוצה, מיקום 1-based).
    מעדכן את hard['fixed'] ומחזיר רשימת שגיאות.
    """
    errors = []
    n = len(active)
    active_set = set(active)
    gap, starts, ends = hard['gap'], hard['starts'], hard['ends']
    fixed = {}
    seen_groups = {}
    for group, pos in fixed_list:
        if group not in active_set:
            continue
        if pos < 1 or pos > n:
            errors.append(f"'{group}' שוריינה למקום {pos}, אבל במופע יש רק {n} ריקודים.")
            continue
        if pos - 1 in fixed and fixed[pos - 1] != group:
            errors.append(f"מקום {pos} שוריין פעמיים: גם ל-'{fixed[pos - 1]}' וגם ל-'{group}'.")
            continue
        if group in seen_groups and seen_groups[group] != pos:
            errors.append(f"'{group}' שוריינה לשני מקומות שונים ({seen_groups[group]} ו-{pos}).")
            continue
        fixed[pos - 1] = group
        seen_groups[group] = pos
    hard['fixed'] = fixed

    if starts and 0 in fixed and fixed[0] not in starts:
        errors.append(f"'{fixed[0]}' שוריינה למקום הראשון, אבל היא לא ברשימת הקבוצות שפותחות את המופע.")
    if ends and (n - 1) in fixed and fixed[n - 1] not in ends:
        errors.append(f"'{fixed[n - 1]}' שוריינה למקום האחרון, אבל היא לא ברשימת הקבוצות שמסיימות את המופע.")
    if starts and 0 not in fixed and all(g in seen_groups for g in starts):
        errors.append("כל קבוצות הפתיחה שוריינו למקומות אחרים, כך שאף אחת לא יכולה לפתוח.")
    if ends and (n - 1) not in fixed and all(g in seen_groups for g in ends):
        errors.append("כל קבוצות הסיום שוריינו למקומות אחרים, כך שאף אחת לא יכולה לסיים.")

    items = sorted(fixed.items())
    for i, (p1, g1) in enumerate(items):
        if p1 > hard['latest'].get(g1, n):
            errors.append(f"'{g1}' שוריינה למקום {p1 + 1}, אבל קבוצות צעירות חייבות לעלות עד מקום {hard['latest'][g1] + 1}.")
        for p2, g2 in items[i + 1:]:
            reason = pair_reason(g1, p1, g2, p2, hard)
            if reason:
                errors.append("סתירה בין שריונים: " + reason + ".")

    if hard['latest']:
        room = min(hard['latest'].values()) + 1
        if len(hard['latest']) > room:
            errors.append(f"יש {len(hard['latest'])} קבוצות צעירות, ורק {room} מקומות בחלק המוקדם של המופע. "
                          "הגדילו את החלק המוקדם או הקטינו את הגיל.")
    size_adj = hard['adj'].get('size', {})
    big = sum(1 for g in active if size_adj.get(g))
    if big > (n + 1) // 2:
        errors.append(f"יש {big} קבוצות גדולות מתוך {n}, ולכן אי אפשר להפריד בין כולן.")

    # בדיקה מהירה: רקדנית שמופיעה בהרבה ריקודים צריכה מספיק ריקודים במופע
    dances_per_dancer = defaultdict(int)
    for g in active:
        for s in group_students.get(g, ()):
            dances_per_dancer[s] += 1
    dancer, count = max(dances_per_dancer.items(), key=lambda kv: kv[1], default=("", 0))
    needed = (count - 1) * (gap + 1) + 1
    if needed > n:
        errors.append(
            f"'{dancer}' משתתפת ב-{count} ריקודים. עם מרווח של {gap} ריקודים צריך לפחות {needed} "
            f"ריקודים במופע, ויש רק {n}. אין סדר אפשרי - הקטינו את המרווח או הוסיפו ריקודים."
        )
    return errors


def edge_groups(rules, n, fixed):
    """קבוצות הפתיחה והסיום שעוד רלוונטיות: מה שהמשתמש כבר קיבע בעצמו גובר על הרשימות."""
    locked = set(fixed.values())
    starts = set() if 0 in fixed else rules['starts'] - locked
    ends = set() if n - 1 in fixed else rules['ends'] - locked
    return starts, ends


class _StopSearch(Exception):
    pass


def search_orders(groups, rules, max_solutions, time_limit, seed=None):
    """
    מחפש סדרים שונים שעומדים בכל כללי החובה.
    ריקודים ב-rules['fixed'] נשארים במקומם; סתירה בין שניים כאלה לא פוסלת, כי המשתמש קבע אותה.
    מחזיר (פתרונות, סטטוס) - סטטוס: 'ok' / 'all_found' / 'impossible' / 'timeout'.
    """
    groups = list(groups)
    n = len(groups)
    if n == 0:
        return [], 'impossible'
    fixed, gap = rules['fixed'], rules['gap']
    locked = set(fixed.values())
    starts, ends = edge_groups(rules, n, fixed)

    def without_locked(g, others):
        return set(others) - locked if g in locked else set(others)

    conf = {g: without_locked(g, rules['conflicts'].get(g, ())) for g in groups}
    adj = {g: without_locked(g, set().union(*(a.get(g, ()) for a in rules['adj'].values()))) for g in groups}
    # not_before[g] = קבוצות שאסור שיופיעו אחרי g
    not_before = {g: without_locked(g, (h for h in groups if h != g and age_excess(g, h, rules) > 0)) for g in groups}
    latest = {g: p for g, p in rules['latest'].items() if g not in locked}
    free_until = [0] * (n + 1)  # כמה משבצות פנויות יש לפני מקום p
    for p in range(n):
        free_until[p + 1] = free_until[p] + (p not in fixed)

    rng = random.Random(seed)
    deadline = time.monotonic() + time_limit
    weight = {g: 1 + len(conf[g]) + len(adj[g]) for g in groups}  # קבוצות עם הרבה התנגשויות קודם

    def fits(g, pos, order, remaining):
        for i in range(1, min(gap, pos) + 1):
            if g in conf[order[-i]]:
                return False
        if pos and g in adj[order[-1]]:
            return False
        for p in range(pos + 1, min(n, pos + gap + 1)):
            if fixed.get(p) in conf[g]:
                return False
        if fixed.get(pos + 1) in adj[g]:
            return False
        if g not in locked:
            if pos > latest.get(g, n):
                return False
            if pos == 0 and starts and g not in starts:
                return False
            if pos == n - 1 and ends and g not in ends:
                return False
        return not_before[g].isdisjoint(remaining)

    state = {'nodes': 0, 'limit': 0}

    def dfs(order, remaining):
        state['nodes'] += 1
        if state['nodes'] > state['limit']:
            raise _StopSearch
        if (state['nodes'] & 255) == 0 and time.monotonic() > deadline:
            raise _StopSearch
        pos = len(order)
        if pos == n:
            return list(order)
        remaining_ends = remaining & ends
        if ends and not remaining_ends:
            return None
        if latest:
            waiting = [latest[g] for g in remaining if g in latest]
            if waiting:
                last = max(waiting)
                if last < pos or len(waiting) > free_until[last + 1] - free_until[pos]:
                    return None
        if pos in fixed:
            cands = [fixed[pos]]
        else:
            cands = [g for g in remaining if g not in locked
                     # קבוצת הסיום האחרונה שנשארה שמורה למקום האחרון
                     and not (pos < n - 1 and g in ends and len(remaining_ends) == 1)]
            cands.sort(key=lambda g: -rng.random() * weight[g] * (0.3 if g in ends else 1.0))
        for g in cands:
            if fits(g, pos, order, remaining):
                order.append(g)
                remaining.discard(g)
                result = dfs(order, remaining)
                order.pop()
                remaining.add(g)
                if result:
                    return result
        return None

    solutions, seen = [], set()
    budget, dup_streak = 4000, 0
    status = 'ok'
    while len(solutions) < max_solutions:
        if time.monotonic() > deadline:
            status = 'timeout'
            break
        state['nodes'], state['limit'] = 0, budget
        try:
            result = dfs([], set(groups))
        except _StopSearch:
            budget = int(budget * 1.5)
            continue
        if result is None:
            status = 'impossible'  # חיפוש מלא הסתיים בלי פתרון - הוכחה שאין סדר חוקי
            break
        key = tuple(result)
        if key in seen:
            dup_streak += 1
            if dup_streak >= 300:
                status = 'all_found'  # כנראה מצאנו את כל הסדרים האפשריים
                break
            continue
        dup_streak = 0
        seen.add(key)
        solutions.append(result)
    return solutions, status


def rest_is_impossible(groups, group_students, rules, gap):
    """בדיקה מהירה: האם ברור מראש שאי אפשר להגיע למרווח הזה (ריקודים מקובעים קרובים מדי, או רקדנית עמוסה)."""
    items = sorted(rules['fixed'].items())
    for i, (p1, g1) in enumerate(items):
        for p2, g2 in items[i + 1:]:
            if p2 - p1 <= gap and g2 in rules['conflicts'].get(g1, ()):
                return True
    counts = defaultdict(int)
    for g in groups:
        for s in group_students.get(g, ()):
            counts[s] += 1
    most = max(counts.values(), default=0)
    return most > 1 and (most - 1) * (gap + 1) + 1 > len(groups)


def raise_rest(groups, group_students, rules, time_limit, seed=None):
    """
    מגדיל את מרווח החובה צעד אחר צעד כל עוד קיים סדר.
    מחזיר (סדר או None, סטטוס, מרווח שהושג, האם הוכח שאי אפשר יותר).
    """
    deadline = time.monotonic() + time_limit
    sols, status = search_orders(groups, rules, 1, time_limit, seed)
    gap = rules['gap']
    if not sols:
        return None, status, gap, False
    best = sols[0]
    if not any(rules['conflicts'].get(g) for g in groups):
        return best, status, gap, False
    while True:
        if rest_is_impossible(groups, group_students, rules, gap + 1):
            return best, status, gap, True
        left = deadline - time.monotonic()
        if left < 0.3:
            return best, status, gap, False
        sols, next_status = search_orders(groups, dict(rules, gap=gap + 1), 1, left * 0.5, seed)
        if not sols:
            return best, status, gap, next_status == 'impossible'
        gap, best = gap + 1, sols[0]


def soft_report(order, soft):
    """
    לכל המלצה פעילה: עד כמה הסדר עומד בה. מחזיר רשימת מילונים עם rule, cost (0 = מושלם, 1 = הכי גרוע) ו-text.
    """
    n, out = len(order), []
    pos_pairs = [(order[i], order[j], j - i) for i in range(n) for j in range(i + 1, n)]

    def add(rule, cost, text):
        out.append({'rule': rule, 'cost': min(1.0, cost), 'text': "מתקיימת במלואה" if cost <= 1e-9 else text})

    if soft['gap']:
        gap = soft['gap']
        close = [(soft['shared'][a].get(b, 0), d) for a, b, d in pos_pairs if d <= gap and b in soft['conflicts'][a]]
        add('rest', sum(s * (gap + 1 - d) for s, d in close) / gap / rest_norm(order, soft),
            f"{sum(s for s, _ in close)} מעברים של רקדניות עם פחות מ-{gap} ריקודים למנוחה")
    if soft['age']:
        excess = [x for x in (age_excess(a, b, soft) for a, b, _ in pos_pairs) if x > 0]
        add('age', sum(excess) / age_norm(order, soft), f"{len(excess)} זוגות ריקודים בסדר גיל הפוך")
    if soft['latest']:
        late = [g for i, g in enumerate(order) if i > soft['latest'].get(g, n)]
        add('young', len(late) / len(soft['latest']), "עולות מאוחר: " + ", ".join(late))
    for rule, idx in (('starts', 0), ('ends', -1)):
        if soft[rule]:
            add(rule, float(order[idx] not in soft[rule]), f"במקום זה: {order[idx]}")
    for rule in ('style', 'size'):
        adj = soft['adj'].get(rule)
        if adj:
            bad = [(a, b) for a, b, d in pos_pairs if d == 1 and b in adj.get(a, ())]
            add(rule, len(bad) / adj_norm(order, adj), "צמודות: " + "; ".join(f"{a} + {b}" for a, b in bad))
    return out


def rest_norm(groups, soft):
    return max(1, sum(sum(soft['shared'][g].values()) for g in groups) / 2)


def age_norm(groups, soft):
    return sum(age_excess(a, b, soft) for a in groups for b in groups if a != b) or 1


def adj_norm(groups, adj):
    return max(1, sum(1 for g in groups if adj.get(g)) - 1)


def soft_match(report):
    """אחוז עמידה כולל בהמלצות (ממוצע). None אם אין המלצות."""
    return round(100 * (1 - sum(r['cost'] for r in report) / len(report)), 1) if report else None


def improve_orders(groups, hard, soft, start_orders, max_solutions, time_limit, seed=None):
    """
    משפר סדרים לפי ההמלצות (simulated annealing): מחליף ומזיז ריקודים לא מקובעים.
    סדר נשמר רק אם הוא עומד בכל כללי החובה. מחזיר סדרים מהטוב לפחות טוב.
    """
    groups = list(groups)
    n, idx = len(groups), {g: i for i, g in enumerate(groups)}
    fixed, locked = hard['fixed'], set(hard['fixed'].values())
    starts, ends = edge_groups(hard, n, fixed)
    HARD = 0.5  # מחיר זמני להפרת חובה, כדי שהחיפוש יוכל לעבור דרכה

    def matrix(value, skip_locked=False):
        return np.array([[0.0 if a == b or (skip_locked and a in locked and b in locked) else value(a, b)
                          for b in groups] for a in groups])

    dist = np.arange(n)[None, :] - np.arange(n)[:, None]
    later, near = (dist > 0).astype(float), (dist == 1).astype(float)
    hard_terms = [
        (matrix(lambda a, b: b in hard['conflicts'].get(a, ()), True), ((dist > 0) & (dist <= hard['gap'])).astype(float)),
        (matrix(lambda a, b: any(b in m.get(a, ()) for m in hard['adj'].values()), True), near),
        (matrix(lambda a, b: age_excess(a, b, hard) > 0, True), later)]
    soft_terms = []
    count = sum(bool(soft[k]) for k in ('gap', 'age', 'latest', 'starts', 'ends')) + sum(bool(a) for a in soft['adj'].values())
    if soft['gap']:
        kernel = np.where((dist > 0) & (dist <= soft['gap']), (soft['gap'] + 1 - dist) / soft['gap'], 0.0)
        norm = rest_norm(groups, soft)
        soft_terms.append((matrix(lambda a, b: soft['shared'][a].get(b, 0) / norm), kernel))
    if soft['age']:
        norm_age = age_norm(groups, soft)
        soft_terms.append((matrix(lambda a, b: age_excess(a, b, soft) / norm_age), later))
    for adj in soft['adj'].values():
        soft_terms.append((matrix(lambda a, b: (b in adj.get(a, ())) / adj_norm(groups, adj)), near))
    hard_terms = [(m, k) for m, k in hard_terms if m.any() and k.any()]
    soft_terms = [(m, k) for m, k in soft_terms if m.any()]

    hard_pos, soft_pos = np.zeros((n, n)), np.zeros((n, n))  # [קבוצה, מקום]
    for g in groups:
        i = idx[g]
        if g not in locked:
            hard_pos[i, hard['latest'].get(g, n) + 1:] += 1
            hard_pos[i, 0] += bool(starts) and g not in starts
            hard_pos[i, n - 1] += bool(ends) and g not in ends
        if soft['latest']:
            soft_pos[i, soft['latest'].get(g, n) + 1:] += 1 / len(soft['latest'])
        soft_pos[i, 0] += bool(soft['starts']) and g not in soft['starts']
        soft_pos[i, n - 1] += bool(soft['ends']) and g not in soft['ends']
    places = np.arange(n)

    def evaluate(order):
        rows, cols = order[:, None], order[None, :]
        bad = hard_pos[order, places].sum() + sum((m[rows, cols] * k).sum() for m, k in hard_terms)
        cost = soft_pos[order, places].sum() + sum((m[rows, cols] * k).sum() for m, k in soft_terms)
        return bad, float(cost)

    rng = random.Random(seed)
    deadline = time.monotonic() + time_limit
    free = [p for p in range(n) if p not in fixed]
    found = {}

    def keep(order, cost):
        found[tuple(order.tolist())] = cost
        if len(found) > 6000:
            for key in sorted(found, key=found.get)[3000:]:
                del found[key]

    starts_pool = [np.array([idx[g] for g in o]) for o in start_orders]
    for o in starts_pool:
        bad, cost = evaluate(o)
        if bad == 0:
            keep(o, cost)
    steps = 250 * max(n, 8)
    best, stale, round_no = min(found.values(), default=float('inf')), 0, 0
    while len(free) > 1 and count and time.monotonic() < deadline and stale < 60:
        if round_no < len(starts_pool):
            cur = starts_pool[round_no].copy()
        else:
            cur = np.empty(n, dtype=int)
            for p, g in fixed.items():
                cur[p] = idx[g]
            rest = [idx[g] for g in groups if g not in locked]
            rng.shuffle(rest)
            cur[free] = rest
        round_no += 1
        bad, cost = evaluate(cur)
        energy = HARD * bad + cost
        for step in range(steps):
            if (step & 63) == 0 and time.monotonic() > deadline:
                break
            temp = 0.25 * (0.008 ** (step / steps))
            new = cur.copy()
            a, b = rng.sample(range(len(free)), 2)
            if rng.random() < 0.5:
                new[free[a]], new[free[b]] = cur[free[b]], cur[free[a]]
            else:  # הזזה: מוציאים ריקוד ומכניסים אותו במקום אחר
                seq = [cur[p] for p in free]
                seq.insert(b, seq.pop(a))
                new[free] = seq
            nbad, ncost = evaluate(new)
            nenergy = HARD * nbad + ncost
            if nenergy <= energy or rng.random() < math.exp((energy - nenergy) / temp):
                cur, energy = new, nenergy
                if nbad == 0:
                    keep(cur, ncost)
        now = min(found.values(), default=float('inf'))
        stale = 0 if now < best - 1e-9 else stale + 1
        best = min(best, now)

    # בוחרים סדרים טובים ששונים זה מזה באמת, ורק אם חסר - משלימים בסדרים דומים
    ranked, chosen, similar = sorted(found, key=found.get), [], []
    for key in ranked:
        if len(chosen) >= max_solutions:
            break
        if all(sum(x != y for x, y in zip(key, other)) >= 4 for other in chosen):
            chosen.append(key)
        elif len(similar) < max_solutions:
            similar.append(key)
    chosen = sorted(chosen + similar[:max_solutions - len(chosen)], key=found.get)
    return [[groups[i] for i in key] for key in chosen]


def plan_show(groups, group_students, hard, soft, maximize_rest, max_solutions, time_limit, seed=None):
    """
    החיפוש המלא: קודם כללי החובה, אחר כך (אם ביקשו) הגדלת המנוחה, ולבסוף שיפור לפי ההמלצות.
    מחזיר מילון: orders, status, gap (המרווח שהושג), proven, raised.
    """
    deadline = time.monotonic() + time_limit
    has_soft = bool(soft_report(list(groups), soft))
    raised = bool(maximize_rest and hard['gap'])
    result = {'orders': [], 'status': 'ok', 'gap': hard['gap'], 'proven': False, 'raised': raised}
    first = []
    if raised:
        order, result['status'], result['gap'], result['proven'] = raise_rest(
            groups, group_students, hard, time_limit * (0.6 if has_soft else 1), seed)
        first = [order] if order else []
        hard = dict(hard, gap=result['gap'])
        if not first and not (has_soft and result['status'] == 'timeout'):
            return result

    def left():
        return max(0.0, deadline - time.monotonic())

    wanted = min(4, max_solutions) if has_soft else max_solutions
    if first or not raised:
        more, result['status'] = search_orders(groups, hard, wanted, left() * (0.5 if has_soft else 1), seed)
        first = more + [o for o in first if o not in more][:max(0, max_solutions - len(more))]
    if result['status'] == 'impossible' and not first:
        return result
    if has_soft:
        first = improve_orders(groups, hard, soft, first, max_solutions, left(), seed)
        result['status'] = 'ok' if first else 'timeout'
    first.sort(key=lambda o: (round(sum(r['cost'] for r in soft_report(o, soft)), 9), *order_score(o, group_students)))
    result['orders'] = first
    return result


def complete_board(slots, groups, group_students, hard, soft, maximize_rest, time_limit, avoid=(), seed=None):
    """
    משלים את המשבצות הריקות. מה שכבר על הלוח לא זז, גם אם הוא מפר אילוץ.
    מחזיר (סדר מלא או None, סטטוס, ריקודים ששחרור של כל אחד מהם לבדו מאפשר פתרון).
    """
    fixed = {i: g for i, g in enumerate(slots) if g is not None}
    for p, g in hard['fixed'].items():
        if p not in fixed and g not in slots:
            fixed[p] = g
    plan = plan_show(groups, group_students, dict(hard, fixed=fixed), soft, maximize_rest, 1 + len(avoid) + 5, time_limit, seed)
    orders = [o for o in plan['orders'] if tuple(o) not in avoid] or plan['orders']
    if orders:
        return orders[0], plan['status'], []
    release, deadline = [], time.monotonic() + 4
    for p, g in enumerate(slots):
        if g is not None and hard['fixed'].get(p) != g and time.monotonic() < deadline:
            fewer = {q: h for q, h in fixed.items() if q != p}
            if search_orders(groups, dict(hard, fixed=fewer), 1, 0.4)[0]:
                release.append(g)
    return None, plan['status'], release


def analyze_order(order, group_students):
    """לכל רקדנית: באילו מקומות היא רוקדת ומה המנוחה הקצרה ביותר שלה (מספר ריקודים בין הופעות)."""
    dancer_slots = defaultdict(list)
    for pos, g in enumerate(order, 1):
        for s in group_students.get(g, ()):
            dancer_slots[s].append(pos)
    rows = []
    for s, slots in dancer_slots.items():
        slots.sort()
        rests = [b - a - 1 for a, b in zip(slots, slots[1:])]
        rows.append({'dancer': s, 'slots': slots, 'min_rest': min(rests) if rests else None})
    rests = [r['min_rest'] for r in rows if r['min_rest'] is not None]
    min_rest = min(rests) if rests else None
    at_min = sum(1 for r in rows if r['min_rest'] == min_rest) if min_rest is not None else 0
    return rows, min_rest, at_min


def order_score(order, group_students):
    """מנוחה מינימלית גדולה יותר = טוב יותר; בשוויון - פחות רקדניות במנוחה המינימלית."""
    _, min_rest, at_min = analyze_order(order, group_students)
    return (-(min_rest if min_rest is not None else 10 ** 6), at_min)


def sync_slots(slots, active):
    """מתאים את הלוח לרשימת הריקודים: ריקוד שהוסר נמחק עם המשבצת שלו, וריקוד חדש מוסיף משבצת ריקה בסוף."""
    active_set, seen, out = set(active), set(), []
    for g in slots:
        if g is None:
            out.append(None)
        elif g in active_set and g not in seen:
            seen.add(g)
            out.append(g)
    while len(out) > len(active):
        last_empty = max(i for i, g in enumerate(out) if g is None)
        out.pop(last_empty)
    return out + [None] * (len(active) - len(out))


def move_dance(slots, group, target):
    """מעביר ריקוד למשבצת (או החוצה, אם target הוא None). אם המשבצת תפוסה - מתבצעת החלפה."""
    new = list(slots)
    src = new.index(group) if group in new else None
    if target is None:
        if src is not None:
            new[src] = None
        return new
    if src is not None:
        new[src] = new[target]
    new[target] = group
    return new


def place_reason(slots, pos, rules):
    """למה הריקוד שנמצא במשבצת pos לא יכול להיות שם. None = הכל תקין."""
    g, n, fixed = slots[pos], len(slots), rules['fixed']
    if pos in fixed and fixed[pos] != g:
        return f"המקום משוריין ל-'{fixed[pos]}'"
    for p, fg in fixed.items():
        if fg == g and p != pos:
            return f"'{g}' משוריינת למקום {p + 1}"
    reach = n if rules['age'] else max(1, rules['gap'])  # סדר גילאים נבדק מול כל הלוח
    for p in sorted(range(max(0, pos - reach), min(n, pos + reach + 1)), key=lambda q: abs(q - pos)):
        other = slots[p] if slots[p] is not None else fixed.get(p)
        if p == pos or other is None or other == g:
            continue
        reason = pair_reason(g, pos, other, p, rules) if pos < p else pair_reason(other, p, g, pos, rules)
        if reason:
            return reason
    if pos > rules['latest'].get(g, n):
        return f"'{g}' היא קבוצה צעירה, וחייבת לעלות עד מקום {rules['latest'][g] + 1}"
    starts, ends = rules['starts'], rules['ends']
    if pos == 0 and starts and g not in starts:
        return f"'{g}' לא ברשימת קבוצות הפתיחה"
    if pos == n - 1 and ends and g not in ends:
        return f"'{g}' לא ברשימת קבוצות הסיום"
    placed = set(slots)
    for allowed, edge, name in ((starts, 0, "הפתיחה"), (ends, n - 1, "הסיום")):
        if (g in allowed and pos != edge and slots[edge] is None and edge not in fixed
                and all(x in placed for x in allowed)):
            return f"'{g}' היא קבוצת {name} האחרונה שנשארה, והיא שמורה למקום {edge + 1}"
    return None


def move_reason(slots, group, target, rules):
    """למה אסור להעביר את group ל-target. בהחלפה נבדקים שני הריקודים."""
    new = move_dance(slots, group, target)
    reason = place_reason(new, target, rules)
    if reason is None and group in slots:
        src = slots.index(group)
        if src != target and new[src] is not None:
            reason = place_reason(new, src, rules)
    return reason


def slot_issues(slots, rules):
    """{משבצת: סיבה} לכל ריקוד ששובץ בניגוד לכללי החובה."""
    found = {i: place_reason(slots, i, rules) for i, g in enumerate(slots) if g is not None}
    return {i: r for i, r in found.items() if r}


def apply_board_events(slots, value, ack, bypass, rules):
    """
    מבצע את הגרירות שהגיעו מהלוח וטרם טופלו. ack = (מזהה הלוח, מספר הפעולה האחרונה שטופלה).
    מחזיר (לוח חדש, ack חדש, הודעת דחייה או "").
    """
    if not isinstance(value, dict) or not value.get("nonce"):
        return slots, ack, ""
    nonce = value["nonce"]
    last = ack[1] if ack[0] == nonce else 0
    known = {g for g in slots if g} | set(rules['conflicts'])
    message = ""
    for ev in value.get("events", []):
        if ev["seq"] <= last:
            continue
        last = ev["seq"]
        group, target = ev["group"], ev["target"]
        if group not in known or (target is not None and not 0 <= target < len(slots)):
            continue
        reason = None if (bypass or target is None) else move_reason(slots, group, target, rules)
        if reason:
            message = f"אי אפשר לשבץ את '{group}' במקום {target + 1}: {reason}"
        else:
            slots = move_dance(slots, group, target)
    return slots, (nonce, last), message


def clamp_int(value, default, limits):
    try:
        return min(max(int(value), limits[0]), limits[1])
    except (TypeError, ValueError, OverflowError):
        return default


def _set_rtl(writer):
    for ws in writer.book.worksheets:
        ws.sheet_view.rightToLeft = True
        for col in ws.columns:
            width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
            ws.column_dimensions[col[0].column_letter].width = min(max(10, width + 2), 60)


def build_order_excel(order, group_students):
    """אקסל לסדר אחד: סדר המופע, רקדניות לפי ריקוד, ולוח זמנים לכל רקדנית."""
    running = pd.DataFrame([
        {"מקום": i, "ריקוד": g or "", "מספר רקדניות": len(group_students[g]) if g else "",
         "רקדניות": ", ".join(sorted(group_students[g])) if g else ""}
        for i, g in enumerate(order, 1)
    ])
    placed = [(i, g) for i, g in enumerate(order, 1) if g]  # משבצת ריקה = None
    max_len = max((len(group_students[g]) for _, g in placed), default=0)
    by_dance = pd.DataFrame({
        f"{i}. {g}": sorted(group_students[g]) + [""] * (max_len - len(group_students[g]))
        for i, g in placed
    })
    rows, _, _ = analyze_order(order, group_students)
    rows.sort(key=lambda r: (r['min_rest'] is None, r['min_rest'] if r['min_rest'] is not None else 0, r['dancer']))
    dancers = pd.DataFrame([
        {"רקדנית": r['dancer'], "מספר ריקודים": len(r['slots']),
         "מקומות במופע": ", ".join(str(s) for s in r['slots']),
         "ריקודים": ", ".join(order[s - 1] for s in r['slots']),
         "מנוחה מינימלית (ריקודים באמצע)": "" if r['min_rest'] is None else r['min_rest']}
        for r in rows
    ])
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
        running.to_excel(writer, index=False, sheet_name="סדר מופע")
        by_dance.to_excel(writer, index=False, sheet_name="רקדניות לפי ריקוד")
        dancers.to_excel(writer, index=False, sheet_name="לוח זמנים לרקדנית")
        _set_rtl(writer)
    return buffer.getvalue()


def build_all_options_excel(solutions, group_students, matches=None):
    rows = []
    for idx, sol in enumerate(solutions, 1):
        _, min_rest, at_min = analyze_order(sol, group_students)
        row = {"אופציה": idx, "מנוחה מינימלית": min_rest, "רקדניות במנוחה המינימלית": at_min}
        if matches:
            row["עמידה בהמלצות (%)"] = matches[idx - 1]
        row.update({f"מקום {i}": g for i, g in enumerate(sol, 1)})
        rows.append(row)
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
        pd.DataFrame(rows).to_excel(writer, index=False, sheet_name="כל האופציות")
        _set_rtl(writer)
    return buffer.getvalue()


# =====================================================================
# לוח הגרירה (רכיב HTML עצמאי, בלי ספריות חיצוניות)
# =====================================================================
BOARD_HTML = r"""<!DOCTYPE html>
<html lang="he" dir="rtl"><head><meta charset="utf-8">
<style>
:root { --bg:#fff; --fg:#262730; --soft:#f3f4f7; --line:#c9ccd6; --ok:#1a8f4c; --bad:#c62f3b; --warn:#a86400; --pick:#2f62d9; }
* { box-sizing:border-box; }
body { margin:0; font-family:"Source Sans Pro","Segoe UI",Arial,sans-serif; color:var(--fg); background:transparent; font-size:15px; }
#status { min-height:44px; padding:8px 12px; border-radius:8px; background:var(--soft); margin-bottom:10px; line-height:1.6; }
#status.bad { color:var(--bad); font-weight:600; }
#wrap { display:flex; gap:14px; height:600px; }
#pool { width:250px; flex:none; overflow-y:auto; border:1px solid var(--line); border-radius:10px; padding:10px; }
#board { flex:1; overflow-y:auto; border:1px solid var(--line); border-radius:10px; padding:10px; }
h4 { margin:0 0 8px; font-size:15px; }
#slots { display:grid; grid-template-columns:repeat(auto-fill,minmax(190px,1fr)); gap:8px; }
.slot { min-height:62px; border:2px dashed var(--line); border-radius:8px; padding:5px 8px; cursor:pointer; }
.slot.full { border-style:solid; background:var(--soft); }
.slot.issue { border-color:var(--warn); }
.top { display:flex; justify-content:space-between; align-items:center; font-size:13px; min-height:22px; }
.num { font-weight:700; }
.x { border:0; background:none; color:inherit; cursor:pointer; font-size:17px; line-height:1; padding:3px 6px; }
.hint { font-size:13px; opacity:.8; }
.chip { cursor:grab; user-select:none; -webkit-user-select:none; font-weight:600; overflow-wrap:anywhere; }
#pool .chip { border:1px solid var(--line); background:var(--soft); border-radius:8px; padding:7px 10px; margin-bottom:6px; }
.chip small { font-weight:400; opacity:.75; }
.picked { outline:3px solid var(--pick); outline-offset:1px; border-radius:6px; }
.slot.can { border-color:var(--ok); }
.slot.cannot { border-color:var(--bad); opacity:.55; }
.slot.cannot .num::after { content:" ⛔"; }
.over { box-shadow:0 0 0 3px var(--pick); }
#ghost { position:fixed; pointer-events:none; z-index:9; background:var(--pick); color:#fff; padding:7px 12px; border-radius:8px; font-weight:600; display:none; }
:focus-visible { outline:3px solid var(--pick); outline-offset:1px; }
@media (max-width:600px) { #wrap { flex-direction:column; height:760px; } #pool { width:auto; height:230px; } #board { min-height:0; } }
</style></head><body>
<div id="status" role="status"></div>
<div id="wrap">
  <div id="pool"><h4 id="poolTitle"></h4><div id="chips"></div></div>
  <div id="board"><div id="slots"></div></div>
</div>
<div id="ghost"></div>
<script>
const $ = id => document.getElementById(id);
const nonce = Math.random().toString(36).slice(2) + Date.now();
const HELP = "גררו ריקוד לכל משבצת. אפשר גם ללחוץ על ריקוד ואז על משבצת. גרירה בין שתי משבצות מחליפה ביניהן.";
let args = null, seq = 0, pending = [], picked = null, drag = null, over = null;

function send(type, data) { window.parent.postMessage(Object.assign({isStreamlitMessage:true, type:type}, data), "*"); }

function moved(slots, g, target) {
  const s = slots.slice(), src = s.indexOf(g);
  if (target === null) { if (src >= 0) s[src] = null; return s; }
  const other = s[target];
  if (src >= 0) s[src] = other;
  s[target] = g;
  return s;
}
function current() { return pending.reduce((s, e) => moved(s, e.group, e.target), args.slots); }
function reasonFor(g, i) {   // בזמן המתנה לשרת הנתונים לא עדכניים, והשרת הוא שמחליט
  if (args.bypass || pending.length) return null;
  return (args.reasons[g] || [])[i] || null;
}
function status(text, bad) { $("status").textContent = text; $("status").className = bad ? "bad" : ""; }

function commit(g, target) {
  picked = null;
  const slots = current();
  if (target === null ? !slots.includes(g) : slots[target] === g) { status(HELP); render(); return; }
  const why = target === null ? null : reasonFor(g, target);
  if (why) { status("אי אפשר לשבץ את '" + g + "' במקום " + (target + 1) + ": " + why, true); render(); return; }
  pending.push({seq: ++seq, group: g, target: target});
  status(HELP);
  send("streamlit:setComponentValue", {value: {nonce: nonce, events: pending}, dataType: "json"});
  render();
}

function chip(g) {
  const el = document.createElement("div");
  el.className = "chip" + (picked === g ? " picked" : "");
  el.dataset.group = g;
  el.textContent = g + " ";
  const s = document.createElement("small");
  s.textContent = "(" + (args.sizes[g] || 0) + ")";
  s.title = "מספר רקדניות";
  el.appendChild(s);
  return el;
}

function render() {
  if (!args) return;
  const slots = current(), used = new Set(slots.filter(Boolean));
  const pool = args.groups.filter(g => !used.has(g));
  $("poolTitle").textContent = pool.length ? "ריקודים שטרם שובצו (" + pool.length + ")" : "כל הריקודים שובצו 🎉";
  $("chips").replaceChildren(...pool.map(g => {
    const c = chip(g); c.tabIndex = 0; c.setAttribute("role", "button"); return c;
  }));
  $("slots").replaceChildren(...slots.map((g, i) => {
    const el = document.createElement("div");
    el.className = "slot" + (g ? " full" : "");
    el.dataset.slot = i; el.tabIndex = 0; el.setAttribute("role", "button");
    el.setAttribute("aria-label", "מקום " + (i + 1) + ": " + (g || "ריק"));
    const top = document.createElement("div"); top.className = "top";
    const num = document.createElement("span"); num.className = "num"; num.textContent = i + 1;
    top.appendChild(num); el.appendChild(top);
    if (g) {
      const x = document.createElement("button");
      x.className = "x"; x.textContent = "×"; x.dataset.remove = g; x.title = "החזר לרשימה";
      x.setAttribute("aria-label", "החזר את " + g + " לרשימה");
      top.appendChild(x); el.appendChild(chip(g));
    } else if (args.pinned[i]) {
      const h = document.createElement("div"); h.className = "hint";
      h.textContent = "📌 משוריין ל: " + args.pinned[i]; el.appendChild(h);
    }
    const iss = args.issues[i];
    if (iss && !pending.length) {
      el.classList.add("issue"); el.title = iss.join("\n"); num.textContent = (i + 1) + " ⚠️";
    }
    return el;
  }));
  paint();
}

function paint() {
  const g = drag && drag.on ? drag.group : picked;
  document.querySelectorAll(".slot").forEach(el => {
    el.classList.remove("can", "cannot", "over");
    if (g && !pending.length && current()[+el.dataset.slot] !== g)
      el.classList.add(reasonFor(g, +el.dataset.slot) ? "cannot" : "can");
  });
  $("pool").classList.toggle("over", over === "pool");
  if (typeof over === "number") {
    const el = document.querySelector('[data-slot="' + over + '"]');
    if (el) el.classList.add("over");
  }
}
function pick(g) {
  picked = picked === g ? null : g;
  status(picked ? "נבחר: '" + g + "'. לחצו על משבצת כדי לשבץ." : HELP);
  render();
}
function targetAt(x, y) {
  const el = document.elementFromPoint(x, y);
  if (!el) return null;
  const s = el.closest("[data-slot]");
  if (s) return +s.dataset.slot;
  return el.closest("#pool") ? "pool" : null;
}
function activate(el) {
  const s = el.closest("[data-slot]"), c = el.closest(".chip");
  if (s) {
    const i = +s.dataset.slot, here = current()[i];
    if (picked && picked !== here) commit(picked, i);
    else if (here) pick(here);
  } else if (c) pick(c.dataset.group);
  else if (picked && el.closest("#pool")) commit(picked, null);
}

document.addEventListener("pointerdown", e => {
  if (e.button !== 0 || e.target.closest(".x")) return;
  const c = e.target.closest(".chip") || (e.target.closest(".slot.full") || document.createElement("i")).querySelector(".chip");
  drag = {group: c ? c.dataset.group : null, x: e.clientX, y: e.clientY, on: false, el: e.target, touch: e.pointerType === "touch", id: e.pointerId};
});
document.addEventListener("pointermove", e => {
  if (!drag || !drag.group || drag.touch) return;
  if (!drag.on) {
    if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 6) return;
    drag.on = true; picked = null;
    document.body.setPointerCapture(drag.id);
    $("ghost").textContent = drag.group; $("ghost").style.display = "block";
  }
  drag.x = e.clientX; drag.y = e.clientY;
  $("ghost").style.left = (e.clientX + 10) + "px"; $("ghost").style.top = (e.clientY + 10) + "px";
  hover();
});
function hover() {
  over = targetAt(drag.x, drag.y);
  const why = typeof over === "number" && current()[over] !== drag.group ? reasonFor(drag.group, over) : null;
  if (why) status("מקום " + (over + 1) + " חסום: " + why, true);
  else status(typeof over === "number" ? "'" + drag.group + "' ← מקום " + (over + 1) : HELP);
  paint();
}
setInterval(() => {   // גלילה אוטומטית כשגוררים לקצה הלוח
  if (!drag || !drag.on) return;
  const b = $("board"), r = b.getBoundingClientRect();
  if (drag.x < r.left || drag.x > r.right) return;
  const d = drag.y < r.top + 40 ? -14 : drag.y > r.bottom - 40 ? 14 : 0;
  if (d) { b.scrollTop += d; hover(); }
}, 30);
document.addEventListener("pointerup", e => {
  if (!drag) return;
  const d = drag, t = d.on ? targetAt(e.clientX, e.clientY) : null;
  stop();
  if (!d.on) { if (Math.hypot(e.clientX - d.x, e.clientY - d.y) < 10) activate(d.el); return; }
  if (t === "pool") commit(d.group, null);
  else if (t !== null) commit(d.group, t);
  else { status(HELP); render(); }
});
document.addEventListener("pointercancel", () => { stop(); render(); });
function stop() { drag = null; over = null; $("ghost").style.display = "none"; }
document.addEventListener("click", e => { const x = e.target.closest(".x"); if (x) commit(x.dataset.remove, null); });
document.addEventListener("keydown", e => {
  if (e.key === "Escape") { stop(); picked = null; status(HELP); render(); }
  if ((e.key === "Enter" || e.key === " ") && !e.target.closest(".x")) { e.preventDefault(); activate(e.target); }
});
document.addEventListener("dragstart", e => e.preventDefault());

window.addEventListener("message", e => {
  if (!e.data || e.data.type !== "streamlit:render") return;
  const first = !args;
  args = e.data.args;
  if (args.ack_nonce === nonce) pending = pending.filter(p => p.seq > args.ack_seq);
  const t = e.data.theme;
  if (t && t.backgroundColor) {
    const st = document.documentElement.style;
    st.setProperty("--fg", t.textColor); st.setProperty("--soft", t.secondaryBackgroundColor);
    if (t.base === "dark") { st.setProperty("--line", "#5a5f6e"); st.setProperty("--ok", "#4cd080"); st.setProperty("--bad", "#ff7b84"); st.setProperty("--warn", "#f0b04a"); st.setProperty("--pick", "#5b86f0"); }
  }
  if (picked && !args.groups.includes(picked)) picked = null;
  if (first) status(HELP);
  if (args.message && args.ack_nonce === nonce) status(args.message, true);
  if (drag && drag.on) paint(); else render();
});
let lastH = 0;
new ResizeObserver(() => {
  const h = document.body.scrollHeight + 4;
  if (window.innerWidth > 0 && h > 60 && h !== lastH) { lastH = h; send("streamlit:setFrameHeight", {height: h}); }
}).observe(document.body);
send("streamlit:componentReady", {apiVersion: 1});
</script></body></html>
"""


# =====================================================================
# ממשק המשתמש
# =====================================================================
@st.cache_data(show_spinner=False)
def load_table(file_bytes, filename):
    return read_table(file_bytes, filename)


@st.cache_data(show_spinner=False)
def load_roster(file_bytes, filename, mapping_items):
    return build_roster(apply_mapping(read_table(file_bytes, filename), dict(mapping_items)))


# roster_sig מייצג את הקובץ; הקו התחתון ב-_group_students אומר ל-Streamlit לא לחשב לו hash
@st.cache_data(show_spinner=False, max_entries=20)
def order_excel_cached(order, roster_sig, _group_students):
    return build_order_excel(list(order), _group_students)


@st.cache_data(show_spinner=False, max_entries=5)
def all_options_excel_cached(solutions, matches, roster_sig, _group_students):
    return build_all_options_excel([list(s) for s in solutions], _group_students, matches)


@st.dialog("התאמת עמודות 🧩", width="large")
def column_mapping_dialog(df, sig, current):
    st.write("בחרו איזו עמודה בקובץ שייכת לכל שדה. מתחת לכל בחירה מוצגות דוגמאות מהקובץ.")
    none_label = {
        'שם משפחה': "— אין עמודה כזו (השם המלא בעמודה אחת) —",
        'גיל': "— אין עמודה כזו —",
    }
    options = [None] + list(df.columns)
    chosen = {}
    for field in REQUIRED_COLS:
        col = current.get(field)
        chosen[field] = st.selectbox(
            f"איזו עמודה שייכת ל-'{field}'?", options=options,
            index=options.index(col) if col in options else 0,
            format_func=lambda c, f=field: none_label.get(f, "— בחרו עמודה —") if c is None else c,
            key=f"map_{sig}_{field}")
        if chosen[field]:
            samples = [clean_text(v) for v in df[chosen[field]].dropna().head(4)]
            st.caption("לדוגמה: " + (", ".join(samples) or "העמודה ריקה"))
    if st.button("✅ אישור", type="primary", key=f"map_ok_{sig}"):
        errors = mapping_errors(chosen)
        for err in errors:
            st.error("❌ " + err)
        if not errors:
            st.session_state.col_maps = {**st.session_state.get('col_maps', {}), sig: chosen}
            st.rerun()


@st.cache_resource(show_spinner=False)
def board_folder(html_text):
    """Streamlit טוען רכיב מתוך תיקייה, לכן כותבים את ה-HTML של הלוח לתיקייה זמנית."""
    folder = tempfile.mkdtemp(prefix="dance_board_")
    with open(os.path.join(folder, "index.html"), "w", encoding="utf-8") as f:
        f.write(html_text)
    return folder


if not os.path.exists(os.path.join(board_folder(BOARD_HTML), "index.html")):
    board_folder.clear()  # מערכת ההפעלה ניקתה את התיקייה הזמנית - יוצרים מחדש
dance_board = components.declare_component("dance_board", path=board_folder(BOARD_HTML))


def remember_slots():
    st.session_state.slots_history = (st.session_state.slots_history + [list(st.session_state.manual_slots)])[-50:]


def undo_board():
    if st.session_state.slots_history:
        st.session_state.manual_slots = st.session_state.slots_history[-1]
        st.session_state.slots_history = st.session_state.slots_history[:-1]


def set_board(order, note=""):
    remember_slots()
    st.session_state.manual_slots = list(order)
    st.session_state.board_note = note


def esc(text):
    return html.escape(str(text))


def show_order_box(order):
    st.markdown(f'<div dir="rtl" class="order-box">{esc(ARROW.join(order))}</div>', unsafe_allow_html=True)


def show_dancer_table(order, group_students, gap, key):
    rows, min_rest, at_min = analyze_order(order, group_students)
    if min_rest is None:
        st.caption("אף רקדנית לא מופיעה ביותר מריקוד אחד.")
        return
    st.markdown(
        f"**מנוחה מינימלית:** {min_rest} ריקודים באמצע &nbsp;|&nbsp; "
        f"**רקדניות עם המנוחה הקצרה ביותר:** {at_min}"
    )
    multi = [r for r in rows if r['min_rest'] is not None]
    multi.sort(key=lambda r: (r['min_rest'], r['dancer']))
    only_tight = st.checkbox("הצג רק רקדניות עם מנוחה קצרה (עד המרווח המינימלי)", value=True, key=f"tight_{key}")
    if only_tight:
        multi = [r for r in multi if r['min_rest'] <= gap]
    df = pd.DataFrame([
        {"רקדנית": r['dancer'], "מנוחה מינימלית": r['min_rest'],
         "מקומות": ", ".join(str(s) for s in r['slots']),
         "ריקודים": ", ".join(order[s - 1] for s in r['slots'])}
        for r in multi
    ])
    if df.empty:
        st.caption("אין רקדניות עם מנוחה קצרה. 🎉")
    else:
        st.dataframe(df, hide_index=True)


def init_state():
    defaults = {
        'manual_slots': [], 'slots_history': [], 'board_ack': ("", 0), 'k_bypass': False, 'k_best': True,
        'completion': None, 'complete_error': "",
        'k_lvl_rest': MUST, 'k_lvl_starts': MUST, 'k_lvl_ends': MUST,
        'k_lvl_age': IGNORE, 'k_lvl_young': IGNORE, 'k_lvl_style': IGNORE, 'k_lvl_size': IGNORE,
        'k_age_dir': AGE_DIRECTIONS[0], 'k_age_tol': 1.0, 'k_young_age': 8, 'k_young_pct': 50,
        'k_styles': "בלט, ג'ז, היפ הופ, מודרני, סטפס", 'k_big_size': 15,
        'board_note': "", 'k_gap': 2, 'k_max_sol': 50, 'k_time': 20,
        'k_starts': [], 'k_ends': [], 'k_num_fixed': 0,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def load_saved_state(data, all_groups):
    """טוען קובץ JSON שמור (תומך גם בפורמטים הישנים). כל הערכים נבדקים לפני שמשנים משהו."""
    if not isinstance(data, dict):
        raise ValueError("מבנה הקובץ לא מוכר")
    valid = set(all_groups)

    def groups_of(key, default=()):
        return [g for g in (norm_name(x) for x in (data.get(key) or default)) if g in valid]

    raw_slots = data.get("manual_slots")
    if raw_slots is None:
        raw_slots = data.get("manual_order") or []
    slots = []
    for x in raw_slots:
        g = norm_name(x) or None
        if g is None or g in valid:
            slots.append(g)

    raw_fixed = data.get("fixed_positions") or []
    if isinstance(raw_fixed, dict):  # פורמט ישן: {"מיקום 0-based": קבוצה}
        fixed_list = [(norm_name(g), int(p) + 1) for p, g in raw_fixed.items()]
    else:
        fixed_list = [(norm_name(item[0]), int(item[1])) for item in raw_fixed]
    fixed_list = [(g, p) for g, p in fixed_list if g in valid]
    selected, starts, ends = groups_of("selected_groups", all_groups), groups_of("start_groups"), groups_of("end_groups")

    ss = st.session_state
    ss.manual_slots, ss.slots_history = slots, []
    ss.k_gap = clamp_int(data.get("gap_size"), 2, GAP_RANGE)
    ss.k_max_sol = clamp_int(data.get("max_solutions"), 50, MAX_SOL_RANGE)
    ss.k_time = clamp_int(data.get("time_limit"), 20, TIME_RANGE)
    ss.k_best = bool(data.get("maximize_rest", True))
    levels = data.get("levels") if isinstance(data.get("levels"), dict) else {}
    for rule in RULE_LABELS:
        default = MUST if rule in ('rest', 'starts', 'ends') else IGNORE
        ss[f"k_lvl_{rule}"] = levels.get(rule) if levels.get(rule) in LEVELS else default
    ss.k_age_dir = data.get("age_dir") if data.get("age_dir") in AGE_DIRECTIONS else AGE_DIRECTIONS[0]
    try:
        ss.k_age_tol = min(max(float(data.get("age_tol", 1.0)), 0.0), 10.0)
    except (TypeError, ValueError):
        ss.k_age_tol = 1.0
    ss.k_young_age = clamp_int(data.get("young_age"), 8, (3, 30))
    ss.k_young_pct = clamp_int(data.get("young_pct"), 50, (10, 90))
    ss.k_big_size = clamp_int(data.get("big_size"), 15, (2, 200))
    if isinstance(data.get("styles"), str):
        ss.k_styles = data["styles"]
    ss.selected_groups = selected or list(all_groups)
    ss.k_starts, ss.k_ends = starts, ends
    ss.k_num_fixed = len(fixed_list)
    for i, (g, p) in enumerate(fixed_list):
        ss[f"fixed_g_{i}"] = g
        ss[f"fixed_p_{i}"] = p
    ss.pop("auto_solutions", None)


def rule_row(rule, help_text):
    """שורה אחת במסך ההגדרות: שם הכלל, בחירת חשיבות, ומקום לפרמטרים. מחזיר (רמה, אזור הפרמטרים)."""
    box = st.container(border=True)
    c1, c2, c3 = box.columns([3, 3, 3])
    c1.markdown(f"**{RULE_LABELS[rule]}**")
    c1.caption(help_text)
    level = c2.radio(f"חשיבות: {RULE_LABELS[rule]}", options=LEVELS, key=f"k_lvl_{rule}",
                     horizontal=True, label_visibility="collapsed")
    return level, c3


def settings_screen(active, group_students, group_ages):
    """מסך הגדרות השיבוץ. מחזיר (הגדרות, רשימת שריונים, אזור להודעות)."""
    n = len(active)
    st.subheader("הגדרות השיבוץ האוטומטי")
    st.markdown("**חובה** - סדר שמפר את הכלל נפסל. **המלצה** - המערכת מתקרבת לכלל ככל האפשר. "
                "**התעלם** - הכלל לא משפיע. כללי החובה חלים גם על לוח השיבוץ הידני.")
    messages = st.container()
    cfg = {'levels': {}}

    cfg['levels']['rest'], box = rule_row('rest', "כמה ריקודים יהיו בין שתי הופעות של אותה רקדנית.")
    cfg['gap'] = int(box.number_input("מספר ריקודים למנוחה", min_value=GAP_RANGE[0], max_value=GAP_RANGE[1], key='k_gap'))
    cfg['best'] = bool(box.checkbox(
        "נסה להגיע ליותר מנוחה מהמינימום", key='k_best', disabled=cfg['levels']['rest'] != MUST,
        help="פועל רק כשהמנוחה היא חובה. מקבל עדיפות על פני כל ההמלצות, "
             "ולכן כדאי לבטל אותו אם חשוב לך יותר לעמוד בהן.")) and cfg['levels']['rest'] == MUST

    cfg['levels']['age'], box = rule_row('age', "לפי הגיל הממוצע בכל קבוצה.")
    cfg['age_dir'] = box.selectbox("כיוון", options=AGE_DIRECTIONS, key='k_age_dir')
    cfg['age_tol'] = float(box.number_input(
        "סטייה מותרת (שנים)", min_value=0.0, max_value=10.0, step=0.5, key='k_age_tol',
        help="עם סטייה של שנה, קבוצה בת 9 יכולה לעלות לפני קבוצה בת 8. כשהכלל הוא חובה, סטייה קטנה "
             "מדי כמעט תמיד תתנגש עם המנוחה."))

    cfg['levels']['young'], box = rule_row('young', "כדי שהקטנות לא יחכו עד סוף המופע.")
    cfg['young_age'] = int(box.number_input("גיל ממוצע עד", min_value=3, max_value=30, key='k_young_age'))
    cfg['young_pct'] = int(box.number_input("יעלו בתוך החלק הראשון של המופע (%)", min_value=10, max_value=90, step=5, key='k_young_pct'))
    young = [g for g in active if group_ages.get(g, 999) <= cfg['young_age']]
    box.caption(f"{len(young)} קבוצות: " + (", ".join(young) or "אין"))

    for rule, key, label in (('starts', 'k_starts', "מי יכולה לפתוח"), ('ends', 'k_ends', "מי יכולה לסיים")):
        cfg['levels'][rule], box = rule_row(rule, "אם בחרת כמה קבוצות, אחת מהן תיבחר. רשימה ריקה - אין הגבלה.")
        cfg[rule] = list(box.multiselect(label, options=active, key=key))

    cfg['levels']['style'], box = rule_row('style', "הסגנון מזוהה לפי מילה שמופיעה בשם הקבוצה.")
    cfg['styles'] = box.text_input("סגנונות (מופרדים בפסיק)", key='k_styles')
    found = [f"{w} ({sum(w in g.lower() for g in active)})" for w in style_words(cfg['styles'])]
    box.caption("נמצאו: " + (", ".join(found) or "אין"))

    cfg['levels']['size'], box = rule_row('size', "כדי להקל על העומס מאחורי הקלעים.")
    cfg['big_size'] = int(box.number_input("קבוצה גדולה היא מ- (רקדניות)", min_value=2, max_value=200, key='k_big_size'))
    big = sum(len(group_students[g]) >= cfg['big_size'] for g in active)
    box.caption(f"{big} קבוצות גדולות מתוך {n}")

    with st.container(border=True):
        st.markdown("**📌 שריון מקומות** - תמיד חובה")
        num_fixed = st.number_input("כמה ריקודים לשריין למקום קבוע?", min_value=0, max_value=n, key='k_num_fixed')
        fixed_list = []
        for i in range(int(num_fixed)):
            col1, col2 = st.columns(2)
            g = col1.selectbox(f"קבוצה {i + 1}", options=active, key=f"fixed_g_{i}")
            p = col2.number_input(f"מיקום {i + 1}", min_value=1, max_value=n, key=f"fixed_p_{i}")
            fixed_list.append((g, int(p)))

    with st.container(border=True):
        st.markdown("**🔍 החיפוש**")
        c1, c2 = st.columns(2)
        c1.number_input("מספר אופציות מקסימלי", min_value=MAX_SOL_RANGE[0], max_value=MAX_SOL_RANGE[1], key='k_max_sol')
        c2.number_input("זמן חישוב מקסימלי (שניות)", min_value=TIME_RANGE[0], max_value=TIME_RANGE[1], key='k_time',
                        help="כשיש המלצות פעילות, יותר זמן נותן בדרך כלל תוצאה טובה יותר.")

    with st.expander("גיל ממוצע וגודל של כל קבוצה"):
        st.dataframe(pd.DataFrame([{"קבוצה": g, "גיל ממוצע": group_ages.get(g), "רקדניות": len(group_students[g])}
                                   for g in active]).sort_values("גיל ממוצע"), hide_index=True)
    return cfg, fixed_list, messages


def show_soft_report(order, soft):
    report = soft_report(order, soft)
    if report:
        st.markdown(f"#### 💡 עמידה בהמלצות: {soft_match(report):g}%")
        st.dataframe(pd.DataFrame([{"המלצה": RULE_LABELS[r['rule']], "עמידה (%)": round(100 * (1 - r['cost']), 1),
                                    "פירוט": r['text']} for r in report]), hide_index=True)


def main():
    st.title("מופע סוף שנה - אופטימיזציית סדר עלייה 🩰")
    init_state()

    st.sidebar.header("⚙️ הגדרות והעלאת נתונים")
    uploaded_file = st.sidebar.file_uploader("העלאת קובץ אקסל או CSV", type=["xlsx", "csv"])
    if uploaded_file is None:
        st.info("👋 אנא העלה קובץ אקסל או CSV בסרגל הצד כדי להתחיל לעבוד.")
        st.caption("העמודות הנדרשות: " + ", ".join(REQUIRED_COLS)
                   + ". אם העמודות נקראות אחרת, ייפתח חלון להתאמה.")
        return

    file_bytes = uploaded_file.getvalue()
    filename = uploaded_file.name
    try:
        table = load_table(file_bytes, filename)
    except Exception as e:
        st.error(f"❌ לא הצלחתי לקרוא את הקובץ: {e}")
        return

    # --- התאמת עמודות: ההתאמה נזכרת לפי כותרות הקובץ ---
    guess, exact = guess_mapping(table.columns)
    col_sig = hashlib.md5(json.dumps(list(table.columns)).encode()).hexdigest()[:10]
    mapping = st.session_state.get('col_maps', {}).get(col_sig) or (guess if exact else None)
    if mapping is None:
        st.warning("⚠️ שמות העמודות בקובץ לא תואמים למה שהאפליקציה מצפה. צריך לבחור איזו עמודה שייכת לכל שדה.")
        clicked = st.button("🧩 פתח את חלון התאמת העמודות", type="primary")
        file_id = hashlib.md5(file_bytes).hexdigest()
        if clicked or st.session_state.get('map_opened_for') != file_id:
            st.session_state.map_opened_for = file_id
            column_mapping_dialog(table, col_sig, guess)
        return
    if st.sidebar.button("🧩 שנה התאמת עמודות"):
        column_mapping_dialog(table, col_sig, mapping)

    mapping_items = tuple(sorted(mapping.items()))
    group_students, conflicts, data_warnings, similar, group_ages = load_roster(file_bytes, filename, mapping_items)
    if not group_students:
        st.error("❌ לא נמצאו בקובץ שורות עם שם תלמידה וקבוצה. בדקו את התאמת העמודות בסרגל הצד.")
        return

    all_groups = sorted(group_students.keys())

    # קובץ אקסל חדש -> מתחילים מכל הקבוצות
    file_sig = hashlib.md5(file_bytes + repr(mapping_items).encode()).hexdigest()
    if st.session_state.get('file_sig') != file_sig:
        st.session_state.file_sig = file_sig
        st.session_state.selected_groups = list(all_groups)
        st.session_state.pop('auto_solutions', None)

    st.success(f"✅ הקובץ נטען: {len(all_groups)} ריקודים, "
               f"{len({s for ss in group_students.values() for s in ss})} רקדניות.")
    for w in data_warnings:
        st.warning("⚠️ " + w)
    if similar:
        with st.expander(f"🔎 {len(similar)} זוגות של שמות דומים - כדאי לבדוק שאלו לא אותה תלמידה"):
            st.write("אם זו אותה תלמידה, תקנו את השם בקובץ והעלו אותו שוב. אחרת המערכת לא תזהה את ההתנגשות שלה.")
            st.dataframe(pd.DataFrame(similar), hide_index=True)

    # --- טעינת מצב שמור (לפני כל הווידג'טים, כדי שאפשר לעדכן אותם) ---
    st.sidebar.subheader("💾 טעינת מצב עבודה קודם")
    uploaded_state = st.sidebar.file_uploader("📤 העלה קובץ JSON של מצב שמור", type=["json"])
    if uploaded_state is not None and st.sidebar.button("🔄 טען את ההגדרות מהקובץ"):
        try:
            load_saved_state(json.loads(uploaded_state.getvalue().decode("utf-8")), all_groups)
            st.rerun()
        except (ValueError, KeyError, TypeError, IndexError, AttributeError) as e:
            st.sidebar.error(f"❌ קובץ השמירה לא תקין: {e}")
    st.sidebar.markdown("---")

    # --- בחירת קבוצות (נשמרת במפתח רגיל, כדי שלא תימחק כשהחלון נסגר) ---
    st.sidebar.subheader("🎭 בחירת ריקודים למופע")
    selected = [g for g in st.session_state.get('selected_groups', all_groups) if g in group_students]
    if not selected:
        selected = list(all_groups)
    st.session_state.selected_groups = selected

    @st.dialog("עריכת קבוצות משתתפות במופע 🩰", width="large")
    def edit_groups_dialog():
        st.write("סמן או הסר את הקבוצות שישתתפו השנה במופע. בסיום לחץ על '✅ שמור ועדכן'.")
        c1, c2, _ = st.columns([1, 1, 3])
        if c1.button("בחר הכל"):
            st.session_state.dlg_sel = list(all_groups)
        if c2.button("נקה הכל"):
            st.session_state.dlg_sel = []
        if 'dlg_sel' not in st.session_state:
            st.session_state.dlg_sel = list(st.session_state.selected_groups)
        st.multiselect("רשימת כל הקבוצות שנמצאו באקסל:", options=all_groups, key='dlg_sel')
        if st.button("✅ שמור ועדכן", type="primary"):
            st.session_state.selected_groups = list(st.session_state.dlg_sel) or list(all_groups)
            del st.session_state['dlg_sel']
            st.rerun()

    if st.sidebar.button("🔍 הרחב וערוך קבוצות בחלון גדול", type="primary"):
        st.session_state.pop('dlg_sel', None)
        edit_groups_dialog()

    active = [g for g in all_groups if g in set(st.session_state.selected_groups)]
    active_set = set(active)
    n = len(active)
    tags_html = "".join(f'<span class="sidebar-tag">{esc(g)}</span>' for g in active)
    st.sidebar.write(f"**קבוצות משתתפות ({n}):**")
    st.sidebar.markdown(
        f'<div style="max-height: 200px; overflow-y: auto; border: 1px solid #eee; padding: 5px; '
        f'border-radius: 8px; background: #fafafa;">{tags_html}</div>', unsafe_allow_html=True)
    st.sidebar.markdown("---")

    # --- ניקוי ערכים שכבר לא תקפים (למשל קבוצה שהוסרה מהמופע) ---
    st.session_state.k_starts = [g for g in st.session_state.k_starts if g in active_set]
    st.session_state.k_ends = [g for g in st.session_state.k_ends if g in active_set]
    st.session_state.k_num_fixed = min(int(st.session_state.k_num_fixed), n)
    for i in range(st.session_state.k_num_fixed):
        if st.session_state.get(f"fixed_g_{i}") not in active_set:
            st.session_state[f"fixed_g_{i}"] = active[0]
        p = st.session_state.get(f"fixed_p_{i}", 1)
        st.session_state[f"fixed_p_{i}"] = min(max(int(p), 1), n)

    tab_report, tab_settings, tab_auto, tab_manual = st.tabs([
        "📊 דוח צימודים אסורים",
        "⚙️ הגדרות השיבוץ",
        "🤖 אופציה 1: שיבוץ אוטומטי חכם",
        "✍️ אופציה 2: שיבוץ ידני חכם",
    ])

    # מסך ההגדרות רץ ראשון, כי כל השאר תלוי בו
    with tab_settings:
        cfg, fixed_list, messages = settings_screen(active, group_students, group_ages)
    gap = cfg['gap']
    rules, soft, notes = make_rules(active, conflicts, group_students, group_ages, cfg, {})
    setting_errors = check_settings(active, group_students, rules, fixed_list)
    for err in setting_errors:
        messages.error("❌ " + err)
    for note in notes:
        messages.warning("⚠️ " + note)
    if setting_errors:
        st.sidebar.error("❌ יש סתירה בהגדרות השיבוץ. הפירוט בטאב 'הגדרות השיבוץ'.")

    # --- לוח השיבוץ הידני: מעדכנים לפני השמירה, כדי שהגיבוי יכלול את הגרירה האחרונה ---
    removed_from_board = [g for g in st.session_state.manual_slots if g is not None and g not in active_set]
    st.session_state.manual_slots = sync_slots(st.session_state.manual_slots, active)

    def handle_board(value):
        slots, ack, message = apply_board_events(
            st.session_state.manual_slots, value, st.session_state.board_ack, st.session_state.k_bypass, rules)
        is_new = ack != st.session_state.board_ack
        if slots != st.session_state.manual_slots:
            remember_slots()
            st.session_state.manual_slots = slots
        st.session_state.board_ack = ack
        if is_new:
            st.session_state.board_message = message
        return is_new

    if not handle_board(st.session_state.get("dance_board")):
        st.session_state.board_message = ""

    # --- שמירה ---
    st.sidebar.markdown("---")
    st.sidebar.subheader("💾 שמירת עבודה נוכחית")
    state_dict = {
        "manual_slots": st.session_state.manual_slots,
        "gap_size": gap,
        "max_solutions": int(st.session_state.k_max_sol),
        "time_limit": int(st.session_state.k_time),
        "maximize_rest": bool(st.session_state.k_best),
        "selected_groups": active,
        "start_groups": cfg['starts'],
        "end_groups": cfg['ends'],
        **{k: cfg[k] for k in ("levels", "age_dir", "age_tol", "young_age", "young_pct", "styles", "big_size")},
        "fixed_positions": [[g, p] for g, p in fixed_list],
    }
    st.sidebar.download_button(
        label="📥 לחץ לשמירת קובץ הגיבוי",
        data=json.dumps(state_dict, ensure_ascii=False, indent=1).encode("utf-8"),
        file_name="dance_state.json", mime="application/json",
    )

    settings_sig = json.dumps([active, cfg, fixed_list], ensure_ascii=False)

    # ------------------------------------------------------------------
    with tab_report:
        st.subheader("ריקודים שלא יכולים להיות קרובים (חולקים רקדניות):")
        rows = []
        for g in active:
            c = conflicts[g] & active_set
            if c:
                shared = set()
                for other in c:
                    shared |= group_students[g] & group_students[other]
                rows.append({"ריקוד / קבוצה": g, "מספר התנגשויות": len(c),
                             "ריקודים מתנגשים": ", ".join(sorted(c)),
                             "רקדניות משותפות": len(shared)})
        if rows:
            df_c = pd.DataFrame(rows).sort_values("מספר התנגשויות", ascending=False)
            st.dataframe(df_c, hide_index=True)
            st.caption("ריקודים עם הרבה התנגשויות הם הקשים ביותר לשיבוץ.")
        else:
            st.write("אין אף חפיפה בין הקבוצות שנבחרו במופע! 🎉")

    # ------------------------------------------------------------------
    with tab_auto:
        st.subheader("ייצור אוטומטי של סדרי עלייה אפשריים")
        st.write("האלגוריתם מחפש סדרים שונים שעומדים בכל כללי החובה, ומדרג אותם לפי ההמלצות "
                 "ואז לפי זמן המנוחה. את הכללים קובעים בטאב 'הגדרות השיבוץ'.")

        if st.button("🚀 סדר אוטומטית", type="primary"):
            if setting_errors:
                st.error("❌ יש בעיה בהגדרות (ראה בטאב 'הגדרות השיבוץ') - תקן לפני הרצה.")
            else:
                with st.spinner(f"מחפש סדרים (עד {int(st.session_state.k_time)} שניות)..."):
                    plan = plan_show(active, group_students, rules, soft, cfg['best'],
                                     int(st.session_state.k_max_sol), float(st.session_state.k_time))
                sols, status, best_note = plan['orders'], plan['status'], ""
                if sols and plan['raised'] and any(rules['conflicts'].values()):
                    best_note = f"המנוחה המינימלית הגדולה ביותר שנמצאה: {plan['gap']} ריקודים באמצע. " + (
                        "נבדק שאי אפשר להגיע ליותר עם כללי החובה הנוכחיים." if plan['proven']
                        else "ייתכן שאפשר יותר - נסו להגדיל את זמן החישוב.")
                st.session_state.auto_solutions = sols
                st.session_state.auto_status = status
                st.session_state.auto_best_note = best_note
                st.session_state.auto_sig = settings_sig

        sols = st.session_state.get("auto_solutions")
        if sols is not None:
            status = st.session_state.get("auto_status")
            if st.session_state.get("auto_sig") != settings_sig:
                st.warning("⚠️ ההגדרות השתנו מאז החישוב האחרון - לחץ שוב על 'סדר אוטומטית'.")
            if not sols:
                if status == 'impossible':
                    st.error("❌ נבדקו כל האפשרויות - אין סדר שמקיים את כל התנאים. "
                             "נסו להעביר כלל מ'חובה' ל'המלצה', להקטין את המנוחה או להסיר שריונים.")
                else:
                    st.error("❌ לא נמצא סדר בזמן שהוקצב. ייתכן שאין סדר אפשרי, או שצריך יותר זמן - "
                             "נסו להגדיל את זמן החישוב או להקל על האילוצים.")
            else:
                msg = f"נמצאו {len(sols)} סדרים שונים"
                if status == 'all_found':
                    msg += " (נראה שאלו כל הסדרים האפשריים)"
                elif status == 'timeout':
                    msg += " (בזמן שהוקצב)"
                st.success(msg + ". הם ממוינים מהטוב לפחות טוב.")
                if st.session_state.get("auto_best_note"):
                    st.info("💤 " + st.session_state.auto_best_note)

                reports = [soft_report(o, soft) for o in sols] if st.session_state.auto_sig == settings_sig else [[]]
                matches = tuple(soft_match(r) for r in reports) if reports[0] else None
                summary = []
                for idx, sol in enumerate(sols, 1):
                    _, min_rest, at_min = analyze_order(sol, group_students)
                    match = {} if matches is None else {"עמידה בהמלצות (%)": matches[idx - 1]}
                    summary.append({"אופציה": idx, **match, "מנוחה מינימלית": min_rest,
                                    "רקדניות במנוחה המינימלית": at_min,
                                    "פותח": sol[0], "מסיים": sol[-1], "סדר": ARROW.join(sol)})
                st.dataframe(pd.DataFrame(summary), hide_index=True)
                st.download_button("⬇️ הורד את כל האופציות לאקסל אחד",
                                   data=all_options_excel_cached(tuple(map(tuple, sols)), matches, file_sig, group_students),
                                   file_name="כל_האופציות.xlsx",
                                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

                st.markdown("---")
                choice = st.selectbox("בחר אופציה לצפייה מפורטת:", options=list(range(1, len(sols) + 1)),
                                      format_func=lambda i: f"אופציה {i}", key="auto_choice")
                sol = sols[choice - 1]
                show_order_box(sol)
                c1, c2 = st.columns(2)
                with c1:
                    st.download_button(f"⬇️ הורד את אופציה {choice} לאקסל",
                                       data=order_excel_cached(tuple(sol), file_sig, group_students),
                                       file_name=f"סדר_הופעות_{choice}.xlsx",
                                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                       key="dl_auto_one")
                with c2:
                    st.button("✍️ העבר לשיבוץ הידני כדי לערוך", on_click=set_board,
                              args=(sol, "הסדר הועבר לטאב 'שיבוץ ידני'."))
                    if st.session_state.board_note:
                        st.success(st.session_state.board_note)
                        st.session_state.board_note = ""
                if matches:
                    show_soft_report(sol, soft)
                st.markdown("#### 👥 זמני מנוחה של הרקדניות")
                show_dancer_table(sol, group_students, gap, key="auto")

    # ------------------------------------------------------------------
    with tab_manual:
        st.subheader("בניית סדר הופעות בגרירה")
        if removed_from_board:
            st.info("ריקודים שהוסרו מהמופע נמחקו גם מהלוח: " + ", ".join(removed_from_board))

        slots = st.session_state.manual_slots
        placed_count = sum(g is not None for g in slots)
        c1, c2, c3 = st.columns([1, 1, 2])
        c1.button("↩️ בטל פעולה אחרונה", key="undo_manual", on_click=undo_board,
                  disabled=not st.session_state.slots_history)
        c2.button("🗑️ רוקן את הלוח", key="reset_manual", on_click=set_board, args=([],),
                  disabled=placed_count == 0)
        c3.checkbox("⚠️ אפשר שיבוץ במשבצת חסומה (עקיפת האילוצים)", key="k_bypass")

        # --- השלמה אוטומטית סביב מה שכבר על הלוח ---
        def run_completion(base, avoid):
            st.session_state.complete_error = ""
            if setting_errors:
                st.session_state.complete_error = "יש סתירה בהגדרות. הפירוט בטאב 'הגדרות השיבוץ'."
                return
            with st.spinner("משלים את הריקודים שנשארו..."):
                full, status, release = complete_board(base, active, group_students, rules, soft, cfg['best'],
                                                       min(10.0, float(st.session_state.k_time)), avoid)
            if full:
                set_board(full)
                st.session_state.completion = {'base': list(base), 'last': full, 'seen': [*avoid, tuple(full)][-30:]}
            elif status == 'impossible':
                st.session_state.complete_error = (
                    "אי אפשר להשלים את הלוח סביב הריקודים ששובצו בלי להפר כלל חובה. " + (
                        "הזזה או הסרה של אחד מאלה תאפשר פתרון: " + ", ".join(release) if release
                        else "נסו להזיז כמה ריקודים, או להעביר כלל מ'חובה' ל'המלצה'."))
            else:
                st.session_state.complete_error = "לא נמצאה השלמה בזמן שהוקצב. נסו להגדיל את זמן החישוב או להקל על הכללים."

        done = st.session_state.completion
        if done and done['last'] != slots:
            done = None
        f1, f2, f3 = st.columns([1, 1, 2])
        if f1.button("✨ השלם את השאר", key="complete_board", type="primary", disabled=placed_count == n):
            run_completion(slots, ())
            st.rerun()
        if done and f2.button("🎲 הצע השלמה אחרת", key="complete_again"):
            run_completion(done['base'], tuple(done['seen']))
            st.rerun()
        if done:
            kept = [g for g in done['base'] if g is not None]
            f3.caption("הריקודים שקיבעת נשארו במקומם: " + ", ".join(kept) if kept else "הלוח היה ריק, והמערכת מילאה את כולו.")
        else:
            f3.caption("הריקודים שכבר על הלוח יישארו במקומם, והמערכת תמלא את המשבצות הריקות.")
        if st.session_state.complete_error:
            st.error("❌ " + st.session_state.complete_error)
            st.session_state.complete_error = ""
        st.markdown(f"**שובצו {placed_count} מתוך {n} ריקודים**")

        issues = slot_issues(slots, rules)
        value = dance_board(
            slots=slots, groups=active, bypass=bool(st.session_state.k_bypass),
            sizes={g: len(group_students[g]) for g in active},
            reasons={g: [None if slots[p] == g else move_reason(slots, g, p, rules) for p in range(n)]
                     for g in active},
            issues=[[issues[i]] if i in issues else None for i in range(n)],
            pinned=[rules['fixed'].get(i) for i in range(n)],
            ack_nonce=st.session_state.board_ack[0], ack_seq=st.session_state.board_ack[1],
            message=st.session_state.board_message, key="dance_board", default=None)
        if handle_board(value):  # גיבוי, למקרה שהערך לא היה זמין בתחילת הריצה
            st.rerun()

        if issues:
            with st.expander(f"⚠️ {len(issues)} ריקודים לא עומדים באילוצים", expanded=True):
                for i, why in sorted(issues.items()):
                    st.write(f"• מקום {i + 1}: {why}")
        elif placed_count == n:
            st.success("🎉 כל הריקודים שובצו, והסדר עומד בכל כללי החובה!")

        if placed_count:
            st.download_button("📥 הורד את הסדר לאקסל", data=order_excel_cached(tuple(slots), file_sig, group_students),
                               file_name="סדר_הופעות_סופי.xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                               key="dl_final")
            if placed_count == n:
                show_soft_report(slots, soft)
            st.markdown("### 👥 זמני מנוחה של הרקדניות")
            show_dancer_table(slots, group_students, gap, key="manual")
            with st.expander("פירוט הרקדניות בכל ריקוד"):
                for pos, dance in enumerate(slots, 1):
                    if dance is None:
                        continue
                    students = sorted(group_students[dance])
                    st.markdown(f"**ריקוד {pos}: {dance}** ({len(students)} רקדניות)")
                    st.write(", ".join(students))


try:
    main()
except Exception as e:  # מציג את השגיאה המלאה במקום להסתיר אותה
    st.error(f"שגיאה לא צפויה: {e}")
    with st.expander("פרטים טכניים (לשליחה למפתח)"):
        st.code(traceback.format_exc())

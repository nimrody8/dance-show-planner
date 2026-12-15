import streamlit as st
import pandas as pd
import io
import json
import time
import random
import html
import hashlib
import traceback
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


def build_roster(df):
    """בונה: רקדניות לכל קבוצה, מטריצת התנגשויות, ורשימת אזהרות על הנתונים."""
    warnings = []
    group_students = defaultdict(set)
    student_ages = defaultdict(set)
    skipped = 0
    for _, row in df.iterrows():
        first = clean_text(row['שם תלמידה'])
        last = clean_text(row['שם משפחה'])
        group = clean_text(row['קבוצה'])
        if not first or not group:
            skipped += 1
            continue
        student = f"{first} {last}".strip()
        group_students[group].add(student)
        age = clean_text(row['גיל'])
        if age:
            student_ages[student].add(age)

    if skipped:
        warnings.append(f"{skipped} שורות באקסל דולגו כי חסר בהן שם תלמידה או קבוצה.")

    same_name = sorted(s for s, ages in student_ages.items() if len(ages) > 1)
    if same_name:
        warnings.append(
            "לשמות הבאים יש באקסל יותר מגיל אחד, ייתכן שאלו שתי תלמידות שונות עם אותו שם: "
            + ", ".join(same_name)
            + ". המערכת מתייחסת אליהן כתלמידה אחת (זה בטוח יותר - במקרה הגרוע תופיע התנגשות מיותרת, "
              "אבל לא תוחמץ התנגשות אמיתית). אם אלו תלמידות שונות, הוסיפו להן הבחנה בשם המשפחה באקסל."
        )

    groups = list(group_students.keys())
    conflicts = {g: set() for g in groups}
    for i, g1 in enumerate(groups):
        for g2 in groups[i + 1:]:
            if group_students[g1] & group_students[g2]:
                conflicts[g1].add(g2)
                conflicts[g2].add(g1)
    return {g: set(s) for g, s in group_students.items()}, conflicts, warnings


def check_settings(active, conflicts, group_students, gap, starts, ends, fixed_list):
    """
    בודק את ההגדרות לפני חיפוש. fixed_list = רשימת (קבוצה, מיקום 1-based).
    מחזיר (שגיאות, מילון שריונים {מיקום 0-based: קבוצה}).
    """
    errors = []
    n = len(active)
    active_set = set(active)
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
        for p2, g2 in items[i + 1:]:
            if p2 - p1 - 1 < gap and g2 in conflicts.get(g1, set()):
                errors.append(
                    f"'{g1}' (מקום {p1 + 1}) ו-'{g2}' (מקום {p2 + 1}) חולקות רקדניות, "
                    f"ויש ביניהן פחות מ-{gap} ריקודים."
                )

    # בדיקה מהירה: רקדנית שמופיעה בהרבה ריקודים צריכה מספיק ריקודים במופע
    dances_per_dancer = defaultdict(int)
    for g in active:
        for s in group_students.get(g, ()):
            dances_per_dancer[s] += 1
    worst = sorted(dances_per_dancer.items(), key=lambda kv: -kv[1])
    for dancer, count in worst:
        needed = (count - 1) * (gap + 1) + 1
        if needed <= n:
            break
        errors.append(
            f"'{dancer}' משתתפת ב-{count} ריקודים. עם מרווח של {gap} ריקודים צריך לפחות {needed} "
            f"ריקודים במופע, ויש רק {n}. אין סדר אפשרי - הקטינו את המרווח או הוסיפו ריקודים."
        )
        break
    return errors, fixed


class _StopSearch(Exception):
    pass


def search_orders(groups, conflicts, gap, starts, ends, fixed, max_solutions, time_limit, seed=None):
    """
    מחפש סדרי הופעה חוקיים ושונים זה מזה.
    כל סבב הוא חיפוש מלא עם סדר ניסיון אקראי, כך שהפתרונות מגוונים.
    מחזיר (פתרונות, סטטוס) - סטטוס: 'ok' / 'all_found' / 'impossible' / 'timeout'.
    """
    groups = list(groups)
    n = len(groups)
    if n == 0:
        return [], 'impossible'
    gset = set(groups)
    conf = {g: conflicts.get(g, set()) & gset for g in groups}
    starts = set(starts) & gset
    ends = set(ends) & gset
    reserved = set(fixed.values())
    rng = random.Random(seed)
    deadline = time.monotonic() + time_limit
    weight = {g: 1 + len(conf[g]) for g in groups}  # קבוצות עם הרבה התנגשויות קודם

    if ends and (n - 1) in fixed and fixed[n - 1] not in ends:
        return [], 'impossible'
    if starts and 0 in fixed and fixed[0] not in starts:
        return [], 'impossible'

    def fits(g, pos, order):
        for i in range(1, min(gap, len(order)) + 1):
            if g in conf[order[-i]]:
                return False
        for p in range(pos + 1, min(n, pos + gap + 1)):
            fg = fixed.get(p)
            if fg is not None and g in conf[fg]:
                return False
        if pos == 0 and starts and g not in starts:
            return False
        if pos == n - 1 and ends and g not in ends:
            return False
        return True

    state = {'nodes': 0, 'limit': 0}

    def dfs(order, remaining):
        state['nodes'] += 1
        if state['nodes'] > state['limit']:
            raise _StopSearch
        if (state['nodes'] & 511) == 0 and time.monotonic() > deadline:
            raise _StopSearch
        pos = len(order)
        if pos == n:
            return list(order)
        remaining_ends = remaining & ends
        if ends and not remaining_ends:
            return None
        if pos in fixed:
            cands = [fixed[pos]] if fixed[pos] in remaining else []
        else:
            cands = []
            for g in remaining:
                if g in reserved:
                    continue
                # קבוצת הסיום האחרונה שנשארה שמורה למקום האחרון
                if pos < n - 1 and g in ends and len(remaining_ends) == 1 and (n - 1) not in fixed:
                    continue
                cands.append(g)
            cands.sort(key=lambda g: -rng.random() * weight[g] * (0.3 if g in ends else 1.0))
        for g in cands:
            if fits(g, pos, order):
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


def find_issues(order, n_total, conflicts, gap, starts, ends, fixed):
    """מחזיר רשימת הפרות אילוצים בסדר נתון (גם סדר חלקי)."""
    issues = []
    for i, g1 in enumerate(order):
        for j in range(i + 1, min(len(order), i + gap + 1)):
            g2 = order[j]
            if g2 in conflicts.get(g1, set()):
                issues.append(
                    f"'{g1}' (מקום {i + 1}) ו-'{g2}' (מקום {j + 1}) חולקות רקדניות, ויש ביניהן רק {j - i - 1} ריקודים."
                )
    for p, g in sorted(fixed.items()):
        if p < len(order) and order[p] != g:
            issues.append(f"מקום {p + 1} שוריין ל-'{g}', אבל כרגע יש בו '{order[p]}'.")
    if order and starts and order[0] not in starts:
        issues.append(f"'{order[0]}' פותחת את המופע, אבל היא לא ברשימת קבוצות הפתיחה.")
    if len(order) == n_total and ends and order[-1] not in ends:
        issues.append(f"'{order[-1]}' מסיימת את המופע, אבל היא לא ברשימת קבוצות הסיום.")
    return issues


def manual_candidates(order, active, conflicts, gap, starts, ends, fixed):
    """לשיבוץ הידני: אילו קבוצות מותרות במקום הבא, ולמה האחרות חסומות."""
    n = len(active)
    pos = len(order)
    remaining = [g for g in active if g not in order]
    reserved_at = {g: p for p, g in fixed.items()}
    remaining_ends = [g for g in remaining if g in ends]
    reasons = {}
    for g in remaining:
        reason = None
        if pos in fixed and fixed[pos] != g:
            reason = f"המקום הזה ({pos + 1}) שוריין ל-'{fixed[pos]}'"
        elif g in reserved_at and reserved_at[g] != pos:
            reason = f"משוריינת למקום {reserved_at[g] + 1}"
        else:
            for i in range(1, min(gap, len(order)) + 1):
                if g in conflicts.get(order[-i], set()):
                    if i == 1:
                        reason = f"חולקת רקדניות עם '{order[-i]}' שהופיעה ממש לפניה"
                    else:
                        reason = f"חולקת רקדניות עם '{order[-i]}' - יהיו ביניהן רק {i - 1} ריקודים"
                    break
            if reason is None:
                for p in range(pos + 1, min(n, pos + gap + 1)):
                    fg = fixed.get(p)
                    if fg is not None and g in conflicts.get(fg, set()):
                        reason = f"חולקת רקדניות עם '{fg}' שמשוריינת למקום {p + 1}"
                        break
            if reason is None and pos == 0 and starts and g not in starts:
                reason = "לא ברשימת קבוצות הפתיחה"
            if reason is None and pos == n - 1 and ends and g not in ends:
                reason = "לא ברשימת קבוצות הסיום"
            if (reason is None and ends and pos < n - 1 and g in ends
                    and len(remaining_ends) == 1 and (n - 1) not in fixed):
                reason = "קבוצת הסיום האחרונה שנשארה - שמורה למקום האחרון"
        reasons[g] = reason
    allowed = [g for g in remaining if reasons[g] is None]
    blocked = {g: r for g, r in reasons.items() if r is not None}
    return allowed, blocked


def _set_rtl(writer):
    for ws in writer.book.worksheets:
        ws.sheet_view.rightToLeft = True
        for col in ws.columns:
            width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
            ws.column_dimensions[col[0].column_letter].width = min(max(10, width + 2), 60)


def build_order_excel(order, group_students):
    """אקסל לסדר אחד: סדר המופע, רקדניות לפי ריקוד, ולוח זמנים לכל רקדנית."""
    running = pd.DataFrame([
        {"מקום": i, "ריקוד": g, "מספר רקדניות": len(group_students[g]),
         "רקדניות": ", ".join(sorted(group_students[g]))}
        for i, g in enumerate(order, 1)
    ])
    max_len = max((len(group_students[g]) for g in order), default=0)
    by_dance = pd.DataFrame({
        f"{i}. {g}": sorted(group_students[g]) + [""] * (max_len - len(group_students[g]))
        for i, g in enumerate(order, 1)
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


def build_all_options_excel(solutions, group_students):
    rows = []
    for idx, sol in enumerate(solutions, 1):
        _, min_rest, at_min = analyze_order(sol, group_students)
        row = {"אופציה": idx, "מנוחה מינימלית": min_rest, "רקדניות במנוחה המינימלית": at_min}
        row.update({f"מקום {i}": g for i, g in enumerate(sol, 1)})
        rows.append(row)
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
        pd.DataFrame(rows).to_excel(writer, index=False, sheet_name="כל האופציות")
        _set_rtl(writer)
    return buffer.getvalue()


# =====================================================================
# ממשק המשתמש
# =====================================================================
@st.cache_data(show_spinner=False)
def parse_excel(file_bytes):
    df = pd.read_excel(io.BytesIO(file_bytes))
    df.columns = [str(c).strip() for c in df.columns]
    missing = [c for c in REQUIRED_COLS if c not in df.columns]
    if missing:
        return None, None, None, missing
    group_students, conflicts, warnings = build_roster(df)
    return group_students, conflicts, warnings, []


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
        'manual_order': [], 'k_gap': 2, 'k_max_sol': 50, 'k_time': 20,
        'k_starts': [], 'k_ends': [], 'k_num_fixed': 0,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def load_saved_state(data, all_groups):
    """טוען קובץ JSON שמור (תומך גם בפורמט של main2.py)."""
    valid = set(all_groups)
    st.session_state.manual_order = [g for g in data.get("manual_order", []) if g in valid]
    st.session_state.k_gap = int(data.get("gap_size", 2))
    st.session_state.k_max_sol = int(data.get("max_solutions", 50))
    st.session_state.k_time = int(data.get("time_limit", 20))
    st.session_state.selected_groups = [g for g in data.get("selected_groups", all_groups) if g in valid] or list(all_groups)
    st.session_state.k_starts = [g for g in data.get("start_groups", []) if g in valid]
    st.session_state.k_ends = [g for g in data.get("end_groups", []) if g in valid]
    raw_fixed = data.get("fixed_positions", [])
    if isinstance(raw_fixed, dict):  # פורמט ישן: {"מיקום 0-based": קבוצה}
        fixed_list = [(g, int(p) + 1) for p, g in raw_fixed.items()]
    else:
        fixed_list = [(item[0], int(item[1])) for item in raw_fixed]
    fixed_list = [(g, p) for g, p in fixed_list if g in valid]
    st.session_state.k_num_fixed = len(fixed_list)
    for i, (g, p) in enumerate(fixed_list):
        st.session_state[f"fixed_g_{i}"] = g
        st.session_state[f"fixed_p_{i}"] = p
    st.session_state.pop("auto_solutions", None)


def main():
    st.title("מופע סוף שנה - אופטימיזציית סדר עלייה 🩰")
    init_state()

    st.sidebar.header("⚙️ הגדרות והעלאת נתונים")
    uploaded_file = st.sidebar.file_uploader("העלאת קובץ אקסל (XLSX)", type=["xlsx"])
    if uploaded_file is None:
        st.info("👋 אנא העלה קובץ אקסל בסרגל הצד כדי להתחיל לעבוד.")
        st.caption("העמודות הנדרשות: " + ", ".join(REQUIRED_COLS))
        return

    file_bytes = uploaded_file.getvalue()
    try:
        group_students, conflicts, data_warnings, missing = parse_excel(file_bytes)
    except Exception as e:
        st.error(f"❌ לא הצלחתי לקרוא את קובץ האקסל: {e}")
        return
    if missing:
        st.error(f"❌ הקובץ אינו תקין! העמודות הבאות חסרות: {', '.join(missing)}")
        st.info("אנא ודא שהעמודות באקסל הן בדיוק: " + ", ".join(f"'{c}'" for c in REQUIRED_COLS))
        return
    if not group_students:
        st.error("❌ לא נמצאו באקסל שורות עם שם תלמידה וקבוצה.")
        return

    all_groups = sorted(group_students.keys())

    # קובץ אקסל חדש -> מתחילים מכל הקבוצות
    file_sig = hashlib.md5(file_bytes).hexdigest()
    if st.session_state.get('file_sig') != file_sig:
        st.session_state.file_sig = file_sig
        st.session_state.selected_groups = list(all_groups)
        st.session_state.pop('auto_solutions', None)

    st.success(f"✅ הקובץ נטען: {len(all_groups)} ריקודים, "
               f"{len({s for ss in group_students.values() for s in ss})} רקדניות.")
    for w in data_warnings:
        st.warning("⚠️ " + w)

    # --- טעינת מצב שמור (לפני כל הווידג'טים, כדי שאפשר לעדכן אותם) ---
    st.sidebar.subheader("💾 טעינת מצב עבודה קודם")
    uploaded_state = st.sidebar.file_uploader("📤 העלה קובץ JSON של מצב שמור", type=["json"])
    if uploaded_state is not None and st.sidebar.button("🔄 טען את ההגדרות מהקובץ"):
        try:
            load_saved_state(json.loads(uploaded_state.getvalue().decode("utf-8")), all_groups)
            st.rerun()
        except (ValueError, KeyError, TypeError, IndexError) as e:
            st.sidebar.error(f"❌ קובץ השמירה לא תקין: {e}")
    st.sidebar.markdown("---")

    st.sidebar.number_input("מרווח מינימלי נדרש (מספר ריקודים באמצע)", min_value=1, max_value=5, key='k_gap')
    gap = int(st.session_state.k_gap)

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

    st.sidebar.subheader("🎯 אילוצי קבוצות מיוחדות")
    starts = st.sidebar.multiselect("קבוצות שיכולות לפתוח את המופע:", options=active, key='k_starts')
    ends = st.sidebar.multiselect("קבוצות שיכולות לסיים את המופע:", options=active, key='k_ends')
    st.sidebar.caption("אם בחרת כמה קבוצות - אחת מהן תפתח / תסיים.")

    st.sidebar.subheader("📌 שריון מיקומים ספציפיים")
    num_fixed = st.sidebar.number_input("כמה מיקומים קבועים להגדיר?", min_value=0, max_value=n, key='k_num_fixed')
    fixed_list = []
    for i in range(int(num_fixed)):
        col1, col2 = st.sidebar.columns(2)
        with col1:
            g = st.selectbox(f"קבוצה {i + 1}", options=active, key=f"fixed_g_{i}")
        with col2:
            p = st.number_input(f"מיקום {i + 1}", min_value=1, max_value=n, key=f"fixed_p_{i}")
        fixed_list.append((g, int(p)))

    setting_errors, fixed = check_settings(active, conflicts, group_students, gap, starts, ends, fixed_list)
    for err in setting_errors:
        st.sidebar.error("❌ " + err)

    st.sidebar.markdown("---")
    st.sidebar.subheader("🤖 הגדרות שיבוץ אוטומטי")
    st.sidebar.number_input("מספר אופציות מקסימלי", min_value=1, max_value=500, key='k_max_sol')
    st.sidebar.number_input("זמן חישוב מקסימלי (שניות)", min_value=3, max_value=300, key='k_time')

    # --- שמירה ---
    st.sidebar.markdown("---")
    st.sidebar.subheader("💾 שמירת עבודה נוכחית")
    state_dict = {
        "manual_order": st.session_state.manual_order,
        "gap_size": gap,
        "max_solutions": int(st.session_state.k_max_sol),
        "time_limit": int(st.session_state.k_time),
        "selected_groups": active,
        "start_groups": starts,
        "end_groups": ends,
        "fixed_positions": [[g, p] for g, p in fixed_list],
    }
    st.sidebar.download_button(
        label="📥 לחץ לשמירת קובץ הגיבוי",
        data=json.dumps(state_dict, ensure_ascii=False, indent=1).encode("utf-8"),
        file_name="dance_state.json", mime="application/json",
    )

    settings_sig = json.dumps([active, gap, sorted(starts), sorted(ends), sorted(fixed.items())], ensure_ascii=False)

    tab_report, tab_auto, tab_manual = st.tabs([
        "📊 דוח צימודים אסורים",
        "🤖 אופציה 1: שיבוץ אוטומטי חכם",
        "✍️ אופציה 2: שיבוץ ידני חכם",
    ])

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
        st.write("האלגוריתם מחפש סדרים שונים זה מזה שעומדים בכל האילוצים, ומדרג אותם: "
                 "קודם סדרים שבהם הרקדניות מקבלות יותר זמן מנוחה בין ריקודים.")

        if st.button("🚀 סדר אוטומטית", type="primary"):
            if setting_errors:
                st.error("❌ יש בעיה בהגדרות (ראה בסרגל הצד) — תקן לפני הרצה.")
            else:
                with st.spinner(f"מחפש סדרים (עד {int(st.session_state.k_time)} שניות)..."):
                    sols, status = search_orders(
                        active, conflicts, gap, starts, ends, fixed,
                        int(st.session_state.k_max_sol), float(st.session_state.k_time))
                sols.sort(key=lambda o: order_score(o, group_students))
                st.session_state.auto_solutions = sols
                st.session_state.auto_status = status
                st.session_state.auto_sig = settings_sig

        sols = st.session_state.get("auto_solutions")
        if sols is not None:
            status = st.session_state.get("auto_status")
            if st.session_state.get("auto_sig") != settings_sig:
                st.warning("⚠️ ההגדרות השתנו מאז החישוב האחרון - לחץ שוב על 'סדר אוטומטית'.")
            if not sols:
                if status == 'impossible':
                    st.error("❌ נבדקו כל האפשרויות - אין סדר שמקיים את כל התנאים. "
                             "נסו להקטין את המרווח, להסיר שריונים או להרחיב את קבוצות הפתיחה/הסיום.")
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

                summary = []
                for idx, sol in enumerate(sols, 1):
                    _, min_rest, at_min = analyze_order(sol, group_students)
                    summary.append({"אופציה": idx, "מנוחה מינימלית": min_rest,
                                    "רקדניות במנוחה המינימלית": at_min,
                                    "פותח": sol[0], "מסיים": sol[-1], "סדר": ARROW.join(sol)})
                st.dataframe(pd.DataFrame(summary), hide_index=True)
                st.download_button("⬇️ הורד את כל האופציות לאקסל אחד",
                                   data=build_all_options_excel(sols, group_students),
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
                                       data=build_order_excel(sol, group_students),
                                       file_name=f"סדר_הופעות_{choice}.xlsx",
                                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                       key="dl_auto_one")
                with c2:
                    if st.button("✍️ העבר לשיבוץ הידני כדי לערוך"):
                        st.session_state.manual_order = list(sol)
                        st.success("הסדר הועבר לטאב 'שיבוץ ידני'.")
                st.markdown("#### 👥 זמני מנוחה של הרקדניות")
                show_dancer_table(sol, group_students, gap, key="auto")

    # ------------------------------------------------------------------
    with tab_manual:
        st.subheader("בניית סדר הופעות אינטראקטיבי")

        order = [g for g in st.session_state.manual_order if g in active_set]
        if len(order) != len(st.session_state.manual_order):
            st.info("ריקודים שהוסרו מהמופע נמחקו גם מהסדר הידני.")
            st.session_state.manual_order = order

        c1, c2 = st.columns(2)
        with c1:
            if st.button("🗑️ אפס סדר הופעות", key="reset_manual"):
                st.session_state.manual_order = []
                st.rerun()
        with c2:
            if st.button("↩️ מחק ריקוד אחרון", key="pop_manual") and order:
                st.session_state.manual_order.pop()
                st.rerun()

        if order:
            st.markdown(f"### 🎬 סדר המופע הנוכחי ({len(order)} מתוך {n}):")
            show_order_box(order)
            issues = find_issues(order, n, conflicts, gap, starts, ends, fixed)
            if issues:
                with st.expander(f"⚠️ {len(issues)} הפרות אילוצים בסדר הנוכחי", expanded=True):
                    for it in issues:
                        st.write("• " + it)
            st.download_button("📥 יצא לאקסל ושמור מקומית", data=build_order_excel(order, group_students),
                               file_name="סדר_הופעות_סופי.xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                               key="dl_final")

            with st.expander("🔀 עריכת הסדר (החלפה / הסרה)"):
                labels = [f"{i}. {g}" for i, g in enumerate(order, 1)]
                e1, e2, e3 = st.columns([2, 2, 1])
                a = e1.selectbox("ריקוד ראשון", options=range(len(order)), format_func=lambda i: labels[i], key="swap_a")
                b = e2.selectbox("ריקוד שני", options=range(len(order)), format_func=lambda i: labels[i], key="swap_b")
                if e3.button("🔁 החלף"):
                    mo = st.session_state.manual_order
                    mo[a], mo[b] = mo[b], mo[a]
                    st.rerun()
                r1, r2 = st.columns([4, 1])
                rm = r1.selectbox("ריקוד להסרה", options=range(len(order)), format_func=lambda i: labels[i], key="rm_idx")
                if r2.button("❌ הסר"):
                    st.session_state.manual_order.pop(rm)
                    st.rerun()
            st.markdown("---")
        else:
            st.warning("טרם שובצו ריקודים. בחר את הריקוד הראשון למטה.")

        remaining = [g for g in active if g not in order]
        if not remaining:
            st.success("🎉 כל הריקודים שובצו בסדר המופע!")
        else:
            allowed, blocked = manual_candidates(order, active, conflicts, gap, starts, ends, fixed)
            bypass = st.checkbox("⚠️ אפשר בחירת קבוצה חסומה (עקיפת האילוצים)")
            options = remaining if bypass else allowed
            if options:
                chosen = st.selectbox(f"בחר את הריקוד למקום {len(order) + 1}:", options=options,
                                      format_func=lambda g: g if g not in blocked else f"{g}  ⛔ ({blocked[g]})",
                                      key="next_dance_select")
                if chosen in blocked:
                    st.warning(f"שים לב: '{chosen}' חסומה - {blocked[chosen]}.")
                if st.button("➕ הוסף לסדר ההופעות"):
                    st.session_state.manual_order.append(chosen)
                    st.rerun()
            else:
                st.error("😭 אין קבוצות שמתאימות למקום הזה. אפשר לחזור צעד אחורה, או לסמן את העקיפה.")
            if blocked:
                with st.expander(f"למה {len(blocked)} קבוצות חסומות כרגע?"):
                    for g, r in sorted(blocked.items()):
                        st.write(f"• **{g}** — {r}")

        if order:
            st.markdown("### 👥 זמני מנוחה של הרקדניות")
            show_dancer_table(order, group_students, gap, key="manual")
            with st.expander("פירוט הרקדניות בכל ריקוד"):
                for pos, dance in enumerate(order, 1):
                    students = sorted(group_students[dance])
                    st.markdown(f"**ריקוד {pos}: {dance}** ({len(students)} רקדניות)")
                    st.write(", ".join(students))


try:
    main()
except Exception as e:  # מציג את השגיאה המלאה במקום להסתיר אותה
    st.error(f"שגיאה לא צפויה: {e}")
    with st.expander("פרטים טכניים (לשליחה למפתח)"):
        st.code(traceback.format_exc())

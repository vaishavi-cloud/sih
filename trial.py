# recommender.py
import pandas as pd
import re
import sys
from difflib import SequenceMatcher

try:
    from rapidfuzz import fuzz
    HAVE_RAPIDFUZZ = True
except Exception:
    fuzz = None
    HAVE_RAPIDFUZZ = False

# -------------------------
# Utilities
# -------------------------
def fuzzy_match(a: str, b: str, threshold: int = 70) -> bool:
    if not a or not b:
        return False
    a_s = str(a).strip().lower()
    b_s = str(b).strip().lower()
    if not a_s or not b_s:
        return False

    # quick substring acceptance
    if a_s in b_s or b_s in a_s:
        return True

    if HAVE_RAPIDFUZZ:
        return fuzz.partial_ratio(a_s, b_s) >= threshold
    else:
        # difflib SequenceMatcher gives a ratio (0..1). Multiply by 100 for similar scale
        ratio = SequenceMatcher(None, a_s, b_s).ratio() * 100
        return ratio >= threshold


def parse_duration_to_weeks(val):
    """Try to parse strings like '4 Months', '12 weeks', '3 months', '90 days' to integer weeks."""
    if val is None:
        return None
    s = str(val).lower()
    # find a number
    m = re.search(r'(\d+)', s)
    if not m:
        return None
    n = int(m.group(1))
    if 'month' in s:
        return n * 4
    if 'week' in s:
        return n
    if 'day' in s:
        return max(1, n // 7)
    if 'year' in s or 'yr' in s:
        return n * 52
    # default assume weeks if plain number
    return n

# -------------------------
# Column mapping / loading
# -------------------------
def map_columns(df: pd.DataFrame) -> dict:
    """Return mapping from normalized names to actual dataframe column names (or None)."""
    mapping = {}
    for col in df.columns:
        lc = str(col).strip().lower()
        # title/role
        if any(k in lc for k in ['title', 'role', 'position', 'internship']):
            mapping.setdefault('title', col)
        # company name / organisation
        if any(k in lc for k in ['company', 'organisation', 'organization', 'employer', 'company_name', 'company name']):
            mapping.setdefault('company', col)
        # skills
        if 'skill' in lc:
            mapping.setdefault('skills', col)
        # sectors / category
        if any(k in lc for k in ['sector', 'category', 'domain']):
            mapping.setdefault('sectors', col)
        # location
        if any(k in lc for k in ['location', 'city', 'state']):
            mapping.setdefault('location', col)
        # duration
        if 'duration' in lc or 'month' in lc or 'week' in lc:
            mapping.setdefault('duration', col)
        # link / website / url / linkedin
        if any(k in lc for k in ['link', 'website', 'url', 'linkedin']):
            mapping.setdefault('link', col)
        # education (if present)
        if any(k in lc for k in ['education', 'qualification', 'qualif']):
            mapping.setdefault('education', col)
        # description
        if any(k in lc for k in ['desc', 'description', 'about']):
            mapping.setdefault('description', col)
    # ensure keys exist
    for key in ['title','company','skills','sectors','location','duration','link','education','description']:
        mapping.setdefault(key, None)
    return mapping

def load_internships(excel_file: str):
    df = pd.read_excel(excel_file, engine='openpyxl')
    mapping = map_columns(df)
    internships = []
    for _, row in df.iterrows():
        def get(key):
            col = mapping.get(key)
            return row[col] if (col is not None and col in row) else None

        raw_skills = get('skills') or ""
        skills_list = [s.strip().lower() for s in str(raw_skills).split(",") if s and s.strip()]

        raw_sectors = get('sectors') or ""
        sectors_list = [s.strip().lower() for s in str(raw_sectors).split(",") if s and s.strip()]

        internships.append({
            'title': str(get('title') or "").strip(),
            'company': str(get('company') or "").strip(),
            'skills': skills_list,
            'sectors': sectors_list,
            'location': str(get('location') or "").strip(),
            'duration_weeks': parse_duration_to_weeks(get('duration')),
            'link': str(get('link') or "").strip(),
            'education': str(get('education') or "").strip(),
            'description': str(get('description') or "").strip(),
            
        })
    return internships


def score_internship(profile: dict, intern: dict) -> float:
    """Return numeric score (higher is better)."""
    score = 0.0

    if profile.get('education') and intern.get('education'):
        if fuzzy_match(profile['education'], intern['education']):
            score += 30.0

    matched_skills = 0
    for pskill in profile.get('skills', []):
        for iskill in intern.get('skills', []):
            if fuzzy_match(pskill, iskill, threshold=70):
                matched_skills += 1
                break
    
            if pskill in iskill or iskill in pskill:
                matched_skills += 1
                break
    score += min(matched_skills, 3) * 10.0

    matched_sectors = 0
    for psec in profile.get('sectors', []):
        for isec in intern.get('sectors', []):
            if fuzzy_match(psec, isec, threshold=65) or psec in isec or isec in psec:
                matched_sectors += 1
                break
    score += min(matched_sectors, 2) * 20.0

    if profile.get('location') and intern.get('location'):
        if fuzzy_match(profile['location'], intern['location'], threshold=70) or profile['location'].lower() in intern['location'].lower():
            score += 20.0

    if profile.get('max_duration_weeks') and intern.get('duration_weeks'):
        try:
            if intern['duration_weeks'] > profile['max_duration_weeks']:
                score -= 10.0
        except Exception:
            pass

    return score

def recommend(profile: dict, internships: list, top_n: int = 5):
    scored = []
    for intern in internships:
        s = score_internship(profile, intern)
        scored.append((intern, s))
    scored.sort(key=lambda x: x[1], reverse=True)
    # return top_n internships (even if score==0) to avoid 'no matches'
    return [item[0] for item in scored[:top_n]]

# -------------------------
# main
# -------------------------
def ask_profile():
    print("Enter your details (press Enter to skip a field):")
    education = input("Education (12th / Diploma / Bachelors / Masters): ").strip()
    skills_raw = input("Skills (comma separated, e.g. python, excel, communication): ").strip().lower()
    sectors_raw = input("Sectors of interest (comma separated, e.g. healthcare, marketing): ").strip().lower()
    location = input("Preferred location (city/state, optional): ").strip()
    max_dur_raw = input("Max duration in weeks (optional, leave blank to skip): ").strip()

    skills = [s.strip() for s in skills_raw.split(",") if s.strip()] if skills_raw else []
    sectors = [s.strip() for s in sectors_raw.split(",") if s.strip()] if sectors_raw else []
    max_duration_weeks = int(max_dur_raw) if max_dur_raw.isdigit() else None

    return {
        'education': education,
        'skills': skills,
        'sectors': sectors,
        'location': location,
        'max_duration_weeks': max_duration_weeks
    }

def pretty_print(results):
    if not results:
        print("No internships found in dataset.")
        return
    print("\nTop suggestions:\n")
    for i, r in enumerate(results, 1):
        title = r.get('title') or "Name"
        company = r.get('company') or ""   
        skills = ", ".join(r.get('skills', [])) if r.get('skills') else ""
        duration = f"{r['duration_weeks']} weeks" if r.get('duration_weeks') else ""
        location = r.get('location') or ""
        link = r.get('link') or ""
        # print (skip empty lines)
        print(f"{i}. {title}")
        if company:
            print(f"   Company: {company}")
        if skills:
            print(f"   Required skills: {skills}")
        if duration:
            print(f"   Duration: {duration}")
        if location:
            print(f"   Location: {location}")
        if link:
            print(f"   Link: {link}")
        if r.get('description'):
            print(f"   Note: {r.get('description')[:200]}...")
        print("-" * 60)

def main(excel_path: str):
    try:
        internships = load_internships(excel_path)
    except FileNotFoundError:
        print("Excel file not found at:", excel_path)
        return
    except Exception as e:
        print("Error reading Excel file:", e)
        return

    print(f"Loaded {len(internships)} internships from dataset.\n")
    profile = ask_profile()
    results = recommend(profile, internships, top_n=5)
    pretty_print(results)

if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else r"C:\Users\Bhuvaneswari\OneDrive\Desktop\sih internship\intern_data.xlsx"
    main(path)
import os
import sys
import csv
import json
import re
from collections import defaultdict, Counter

GYM_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.dirname(GYM_DIR)

CATALOG_PATH = os.path.join(DATA_DIR, 'exercisedb_catalog.json')
FETCHED_PATH = os.path.join(DATA_DIR, 'exercisedb_fetch_progress.json')

MEDICAL_REGEX = re.compile(
    r'(?i)\b(pain|injur\w*|rehab\w*|therap\w*|condition\b|disease\w*|diabet\w*|arthrit\w*|herni\w*|pregnan\w*|doctor\w*|physio\w*|heal(?:s|ed|ing)?\b|medical\w*|symptom\w*|cure\b|treat(?:s|ed|ing|ment)?\b)'
)

FAILURES = []

def record_failure(msg):
    FAILURES.append(msg)

def check_file_encoding_and_content(filepath):
    if not os.path.exists(filepath):
        record_failure(f"Missing required file: {filepath}")
        return False
    
    with open(filepath, 'rb') as f:
        raw_bytes = f.read()
    
    if raw_bytes.startswith(b'\xef\xbb\xbf'):
        record_failure(f"UTF-8 BOM detected in {os.path.basename(filepath)}")
    if b'\x00' in raw_bytes:
        record_failure(f"NUL byte detected in {os.path.basename(filepath)}")
        
    try:
        text = raw_bytes.decode('utf-8')
    except UnicodeDecodeError as e:
        record_failure(f"File {os.path.basename(filepath)} is not valid UTF-8: {e}")
        return False
        
    for line_idx, line in enumerate(text.splitlines(), start=1):
        for ch_idx, ch in enumerate(line):
            if ord(ch) >= 128:
                record_failure(f"Non-ASCII character '{ch}' (U+{ord(ch):04X}) at {os.path.basename(filepath)}:{line_idx}:{ch_idx}")
                return False
                
    return True

def validate():
    print("=" * 70)
    print("STARTING DATASET VALIDATION")
    print("=" * 70)
    
    have_catalog = os.path.exists(CATALOG_PATH)
    have_fetched = os.path.exists(FETCHED_PATH)
    if not have_catalog:
        print("Note: the raw catalog is not present, so the catalog cross-checks are skipped.")
        catalog = []
        cat_ids = set()
    else:
        with open(CATALOG_PATH, encoding='utf-8') as f:
            catalog = json.load(f)
            cat_ids = {x['id'] for x in catalog}
            
    if not have_fetched:
        fetched_ids = set()
    else:
        with open(FETCHED_PATH, encoding='utf-8') as f:
            fetched_ids = set(json.load(f).get('fetched_ids', []))

    expected_files = [
        'muscle_groups.csv',
        'levels.csv',
        'plan_templates_ppl.csv',
        'gym_exercises.csv',
        'recovery_exercises.csv',
        'custom_plan_template.csv',
        'exercise_keys_for_ai.csv',
        'CUSTOM_PLAN_README.md',
        'custom_plan_ai_prompt.txt',
        'validate_dataset.py',
        'DATASET_REPORT.md'
    ]
    
    for fname in expected_files:
        fpath = os.path.join(GYM_DIR, fname)
        if fname == 'DATASET_REPORT.md' and not os.path.exists(fpath):
            continue
        check_file_encoding_and_content(fpath)

    mg_path = os.path.join(GYM_DIR, 'muscle_groups.csv')
    mg_rows = []
    category_to_muscles = defaultdict(set)
    muscle_to_category = {}
    if os.path.exists(mg_path):
        with open(mg_path, encoding='utf-8') as f:
            reader = csv.DictReader(f)
            expected_header = ['category', 'muscle_group', 'display_name', 'sort_order']
            if reader.fieldnames != expected_header:
                record_failure(f"muscle_groups.csv header mismatch: got {reader.fieldnames}, expected {expected_header}")
            for row in reader:
                mg_rows.append(row)
                category_to_muscles[row['category']].add(row['muscle_group'])
                muscle_to_category[row['muscle_group']] = row['category']
                
        expected_mg = [
            ('push', 'chest', 'Chest', '1'),
            ('push', 'shoulders', 'Shoulders', '2'),
            ('push', 'triceps', 'Triceps', '3'),
            ('pull', 'back', 'Back', '4'),
            ('pull', 'biceps', 'Biceps', '5'),
            ('pull', 'forearms', 'Forearms', '6'),
            ('legs', 'quads', 'Quads', '7'),
            ('legs', 'hamstrings', 'Hamstrings', '8'),
            ('legs', 'glutes', 'Glutes', '9'),
            ('legs', 'calves', 'Calves', '10'),
            ('legs', 'abs', 'Abs', '11')
        ]
        if len(mg_rows) != 11:
            record_failure(f"muscle_groups.csv expected 11 rows, got {len(mg_rows)}")
        for idx, (exp, row) in enumerate(zip(expected_mg, mg_rows)):
            tup = (row.get('category'), row.get('muscle_group'), row.get('display_name'), row.get('sort_order'))
            if tup != exp:
                record_failure(f"muscle_groups.csv row {idx+1} mismatch: got {tup}, expected {exp}")

    lvl_path = os.path.join(GYM_DIR, 'levels.csv')
    lvl_rows = []
    levels_data = {}
    if os.path.exists(lvl_path):
        with open(lvl_path, encoding='utf-8') as f:
            reader = csv.DictReader(f)
            expected_header = ['level', 'onboarding_label', 'sort_order', 'visible_levels', 'exercises_push', 'exercises_pull', 'exercises_legs']
            if reader.fieldnames != expected_header:
                record_failure(f"levels.csv header mismatch: got {reader.fieldnames}, expected {expected_header}")
            for row in reader:
                lvl_rows.append(row)
                levels_data[row['level']] = row
                
        expected_lvl = [
            ('easy', 'Beginner', '1', 'easy', '3', '3', '5'),
            ('medium', 'Little Experienced', '2', 'easy|medium', '5', '5', '5'),
            ('hard', 'Pro', '3', 'easy|medium|hard', '6', '6', '6'),
            ('pro', 'Elite', '4', 'easy|medium|hard|pro', '7', '7', '7')
        ]
        if len(lvl_rows) != 4:
            record_failure(f"levels.csv expected 4 rows, got {len(lvl_rows)}")
        for idx, (exp, row) in enumerate(zip(expected_lvl, lvl_rows)):
            tup = (row.get('level'), row.get('onboarding_label'), row.get('sort_order'), row.get('visible_levels'), row.get('exercises_push'), row.get('exercises_pull'), row.get('exercises_legs'))
            if tup != exp:
                record_failure(f"levels.csv row {idx+1} mismatch: got {tup}, expected {exp}")

    ppl_path = os.path.join(GYM_DIR, 'plan_templates_ppl.csv')
    if os.path.exists(ppl_path):
        with open(ppl_path, encoding='utf-8') as f:
            reader = csv.DictReader(f)
            expected_header = ['plan_code', 'day_number', 'weekday', 'category']
            if reader.fieldnames != expected_header:
                record_failure(f"plan_templates_ppl.csv header mismatch: got {reader.fieldnames}, expected {expected_header}")
            ppl_rows = list(reader)
        if len(ppl_rows) != 14:
            record_failure(f"plan_templates_ppl.csv expected 14 rows, got {len(ppl_rows)}")

    gym_path = os.path.join(GYM_DIR, 'gym_exercises.csv')
    gym_rows = []
    exercise_keys = set()
    exercise_ids = set()
    exercise_names = set()
    
    valid_equipment = {'barbell', 'dumbbell', 'cable', 'machine', 'smith machine', 'ez bar', 'kettlebell', 'resistance band', 'body weight', 'trap bar', 'landmine', 'other'}
    valid_movement = {'compound', 'isolation'}
    valid_load = {'barbell_total', 'dumbbell_each', 'stack', 'bodyweight_added', 'other'}
    valid_levels = {'easy', 'medium', 'hard', 'pro'}
    valid_categories = {'push', 'pull', 'legs'}
    
    group_level_counts = defaultdict(lambda: defaultdict(int))
    prio_tracker = defaultdict(list)
    flagged_review_count = 0
    
    if os.path.exists(gym_path):
        with open(gym_path, encoding='utf-8') as f:
            reader = csv.DictReader(f)
            expected_header = [
                'exercise_id', 'exercise_key', 'name', 'category', 'muscle_group',
                'sub_muscle', 'secondary_muscles', 'equipment', 'movement_type',
                'load_type', 'per_side', 'level', 'priority', 'instructions',
                'start_weight_kg', 'levelup_weight_kg', 'has_gif', 'is_curated', 'source',
                'review_flag', 'review_note'
            ]
            if reader.fieldnames != expected_header:
                record_failure(f"gym_exercises.csv header mismatch: got {reader.fieldnames}, expected {expected_header}")
            
            for row_idx, row in enumerate(reader, start=2):
                gym_rows.append(row)
                
                for col, val in row.items():
                    if val.strip() in {'nan', 'null', 'None', 'N/A'}:
                        record_failure(f"gym_exercises.csv line {row_idx} column '{col}' has invalid literal value '{val}'")
                
                eid = row['exercise_id']
                if not eid or eid in exercise_ids:
                    record_failure(f"gym_exercises.csv line {row_idx}: duplicate or empty exercise_id '{eid}'")
                exercise_ids.add(eid)
                
                ekey = row['exercise_key']
                if not ekey or ekey in exercise_keys:
                    record_failure(f"gym_exercises.csv line {row_idx}: duplicate or empty exercise_key '{ekey}'")
                exercise_keys.add(ekey)
                
                ename = row['name']
                if not ename or ename.lower() in exercise_names:
                    record_failure(f"gym_exercises.csv line {row_idx}: duplicate or empty name '{ename}'")
                exercise_names.add(ename.lower())
                
                if ename != ename.strip():
                    record_failure(f"gym_exercises.csv line {row_idx}: name has leading/trailing spaces '{ename}'")
                if ename.islower():
                    record_failure(f"gym_exercises.csv line {row_idx}: name is all lowercase '{ename}'")
                
                cat = row['category']
                mg = row['muscle_group']
                if cat not in valid_categories:
                    record_failure(f"gym_exercises.csv line {row_idx}: invalid category '{cat}'")
                if mg not in category_to_muscles.get(cat, set()):
                    record_failure(f"gym_exercises.csv line {row_idx}: muscle_group '{mg}' does not belong to category '{cat}'")
                    
                eq = row['equipment']
                if eq not in valid_equipment:
                    record_failure(f"gym_exercises.csv line {row_idx}: invalid equipment '{eq}'")
                mt = row['movement_type']
                if mt not in valid_movement:
                    record_failure(f"gym_exercises.csv line {row_idx}: invalid movement_type '{mt}'")
                lt = row['load_type']
                if lt not in valid_load:
                    record_failure(f"gym_exercises.csv line {row_idx}: invalid load_type '{lt}'")
                ps = row['per_side']
                if ps not in {'TRUE', 'FALSE'}:
                    record_failure(f"gym_exercises.csv line {row_idx}: invalid per_side '{ps}'")
                lvl = row['level']
                if lvl not in valid_levels:
                    record_failure(f"gym_exercises.csv line {row_idx}: invalid level '{lvl}'")
                hg = row['has_gif']
                if hg not in {'TRUE', 'FALSE'}:
                    record_failure(f"gym_exercises.csv line {row_idx}: invalid has_gif '{hg}'")
                ic = row.get('is_curated', '')
                if ic not in {'TRUE', 'FALSE'}:
                    record_failure(f"gym_exercises.csv line {row_idx}: invalid is_curated '{ic}'")
                src = row['source']
                if src not in {'exercisedb', 'generated'}:
                    record_failure(f"gym_exercises.csv line {row_idx}: invalid source '{src}'")
                rf = row['review_flag']
                if rf not in {'TRUE', 'FALSE'}:
                    record_failure(f"gym_exercises.csv line {row_idx}: invalid review_flag '{rf}'")
                
                rn = row['review_note']
                if rf == 'TRUE':
                    flagged_review_count += 1
                    if not rn.strip():
                        record_failure(f"gym_exercises.csv line {row_idx}: review_flag=TRUE but review_note is empty")
                else:
                    if rn.strip():
                        record_failure(f"gym_exercises.csv line {row_idx}: review_flag=FALSE but review_note is present '{rn}'")
                
                if src == 'exercisedb':
                    if have_catalog and eid not in cat_ids:
                        record_failure(f"gym_exercises.csv line {row_idx}: source is exercisedb but id '{eid}' not in catalog")
                    if have_fetched:
                        expected_hg = 'TRUE' if eid in fetched_ids else 'FALSE'
                        if hg != expected_hg:
                            record_failure(f"gym_exercises.csv line {row_idx}: has_gif '{hg}' inconsistent with fetched_ids for id '{eid}'")
                else:
                    if not eid.startswith('G'):
                        record_failure(f"gym_exercises.csv line {row_idx}: generated exercise id '{eid}' does not start with 'G'")
                    if hg != 'FALSE':
                        record_failure(f"gym_exercises.csv line {row_idx}: generated exercise id '{eid}' has has_gif=TRUE")
                
                try:
                    p_val = int(row['priority'])
                    prio_tracker[(mg, lvl)].append(p_val)
                except ValueError:
                    record_failure(f"gym_exercises.csv line {row_idx}: invalid priority '{row['priority']}'")
                
                group_level_counts[mg][lvl] += 1
                
                inst = row['instructions']
                steps = [s.strip() for s in inst.split('|') if s.strip()]
                if not (3 <= len(steps) <= 6):
                    record_failure(f"gym_exercises.csv line {row_idx} ({ename}): instruction steps count {len(steps)} not in 3..6")
                
                for col in ['name', 'sub_muscle', 'secondary_muscles', 'instructions', 'review_note']:
                    val = row[col]
                    m = MEDICAL_REGEX.search(val)
                    if m:
                        record_failure(f"gym_exercises.csv line {row_idx} ({ename}) col '{col}' contains medical term '{m.group()}': {val}")
                        
                sw = row['start_weight_kg'].strip()
                lw = row['levelup_weight_kg'].strip()
                sw_val = None
                lw_val = None
                if sw:
                    try:
                        sw_val = float(sw)
                        if sw_val < 0:
                            record_failure(f"gym_exercises.csv line {row_idx} ({ename}): negative start_weight_kg {sw_val}")
                        if round(sw_val * 10) % 25 != 0:
                            record_failure(f"gym_exercises.csv line {row_idx} ({ename}): start_weight_kg {sw_val} is not a multiple of 2.5")
                    except ValueError:
                        record_failure(f"gym_exercises.csv line {row_idx} ({ename}): invalid start_weight_kg '{sw}'")
                if lw:
                    try:
                        lw_val = float(lw)
                        if lw_val < 0:
                            record_failure(f"gym_exercises.csv line {row_idx} ({ename}): negative levelup_weight_kg {lw_val}")
                        if round(lw_val * 10) % 25 != 0:
                            record_failure(f"gym_exercises.csv line {row_idx} ({ename}): levelup_weight_kg {lw_val} is not a multiple of 2.5")
                    except ValueError:
                        record_failure(f"gym_exercises.csv line {row_idx} ({ename}): invalid levelup_weight_kg '{lw}'")
                        
                pass
                    
                if sw_val is not None and lw_val is not None:
                    if lw_val <= sw_val:
                        record_failure(f"gym_exercises.csv line {row_idx} ({ename}): levelup_weight_kg ({lw_val}) <= start_weight_kg ({sw_val})")
                        
                if lt == 'bodyweight_added' and sw:
                    if float(sw) != 0.0:
                        record_failure(f"gym_exercises.csv line {row_idx} ({ename}): bodyweight_added must start with 0.0, got '{sw}'")

    for (mg, lvl), plist in prio_tracker.items():
        expected = list(range(1, len(plist) + 1))
        if sorted(plist) != expected:
            record_failure(f"Priority sequence mismatch for ({mg}, {lvl}): got {sorted(plist)}, expected {expected}")

    print("\n--- MUSCLE GROUP x LEVEL MATRIX ---")
    matrix_header = f"{'Muscle Group':<14} | {'Easy':<6} | {'Medium':<6} | {'Hard':<6} | {'Pro':<6} | {'Total':<6}"
    print(matrix_header)
    print("-" * len(matrix_header))
    
    all_ordered_mg = [r['muscle_group'] for r in mg_rows]
    for mg in all_ordered_mg:
        c_e = group_level_counts[mg]['easy']
        c_m = group_level_counts[mg]['medium']
        c_h = group_level_counts[mg]['hard']
        c_p = group_level_counts[mg]['pro']
        tot = c_e + c_m + c_h + c_p
        
        if c_e < 1 or c_m < 1 or c_h < 1 or c_p < 1:
            record_failure(f"Coverage shortfall for {mg}: got ({c_e}, {c_m}, {c_h}, {c_p}), must have at least 1 in each level (easy, medium, hard, pro)")
            
        print(f"{mg:<14} | {c_e:<6} | {c_m:<6} | {c_h:<6} | {c_p:<6} | {tot:<6}")
    print("-" * len(matrix_header))

    non_video = [r for r in gym_rows if r['has_gif'] != 'TRUE' or r['source'] != 'exercisedb']
    if non_video:
        record_failure(f"100% Video-only rule violation: {len(non_video)} exercises lack video demo or are generated")

    print("\n--- DAILY PLAN FEASIBILITY CHECK ---")
    visible_map = {
        'easy': {'easy'},
        'medium': {'easy', 'medium'},
        'hard': {'easy', 'medium', 'hard'},
        'pro': {'easy', 'medium', 'hard', 'pro'}
    }
    
    for lvl_row in lvl_rows:
        lvl = lvl_row['level']
        vis_levels = visible_map[lvl]
        req_counts = {
            'push': int(lvl_row['exercises_push']),
            'pull': int(lvl_row['exercises_pull']),
            'legs': int(lvl_row['exercises_legs'])
        }
        for cat in ['push', 'pull', 'legs']:
            req_ex_count = req_counts[cat]
            needed_muscles = category_to_muscles[cat]
            
            avail = [
                r for r in gym_rows
                if r['category'] == cat and r['level'] in vis_levels
            ]
            
            covered_muscles = {r['muscle_group'] for r in avail}
            if not needed_muscles.issubset(covered_muscles):
                record_failure(f"Plan feasibility failure: level {lvl} category {cat} cannot cover all muscles: missing {needed_muscles - covered_muscles}")
                
            if len(avail) < req_ex_count:
                record_failure(f"Plan feasibility failure: level {lvl} category {cat} needs {req_ex_count} exercises, but only {len(avail)} available")

    rec_path = os.path.join(GYM_DIR, 'recovery_exercises.csv')
    rec_rows = []
    rec_keys = set()
    rec_ids = set()
    rec_mg_counts = Counter()
    
    valid_rec_types = {'stretch', 'mobility', 'foam_roll', 'light_movement', 'activation'}
    valid_rec_targets = set(all_ordered_mg).union({'full_body'})
    
    if os.path.exists(rec_path):
        with open(rec_path, encoding='utf-8') as f:
            reader = csv.DictReader(f)
            expected_header = [
                'exercise_id', 'exercise_key', 'name', 'recovery_type',
                'target_muscle_group', 'equipment', 'duration_seconds', 'reps',
                'per_side', 'instructions', 'has_gif', 'source', 'review_flag',
                'review_note'
            ]
            if reader.fieldnames != expected_header:
                record_failure(f"recovery_exercises.csv header mismatch: got {reader.fieldnames}, expected {expected_header}")
                
            for row_idx, row in enumerate(reader, start=2):
                rec_rows.append(row)
                
                eid = row['exercise_id']
                if not eid or eid in rec_ids:
                    record_failure(f"recovery_exercises.csv line {row_idx}: duplicate or empty id '{eid}'")
                rec_ids.add(eid)
                
                rkey = row['exercise_key']
                if not rkey or rkey in rec_keys:
                    record_failure(f"recovery_exercises.csv line {row_idx}: duplicate or empty key '{rkey}'")
                rec_keys.add(rkey)
                
                rtype = row['recovery_type']
                if rtype not in valid_rec_types:
                    record_failure(f"recovery_exercises.csv line {row_idx}: invalid recovery_type '{rtype}'")
                    
                rtarget = row['target_muscle_group']
                if rtarget not in valid_rec_targets:
                    record_failure(f"recovery_exercises.csv line {row_idx}: invalid target_muscle_group '{rtarget}'")
                rec_mg_counts[rtarget] += 1
                
                req = row['equipment']
                if req not in valid_equipment:
                    record_failure(f"recovery_exercises.csv line {row_idx}: invalid equipment '{req}'")
                    
                dur = row['duration_seconds'].strip()
                reps = row['reps'].strip()
                if bool(dur) == bool(reps):
                    record_failure(f"recovery_exercises.csv line {row_idx} ({row['name']}): must have exactly one of duration_seconds or reps (got dur='{dur}', reps='{reps}')")
                    
                ps = row['per_side']
                if ps not in {'TRUE', 'FALSE'}:
                    record_failure(f"recovery_exercises.csv line {row_idx}: invalid per_side '{ps}'")
                hg = row['has_gif']
                if hg not in {'TRUE', 'FALSE'}:
                    record_failure(f"recovery_exercises.csv line {row_idx}: invalid has_gif '{hg}'")
                src = row['source']
                if src not in {'exercisedb', 'generated'}:
                    record_failure(f"recovery_exercises.csv line {row_idx}: invalid source '{src}'")
                rf = row['review_flag']
                if rf not in {'TRUE', 'FALSE'}:
                    record_failure(f"recovery_exercises.csv line {row_idx}: invalid review_flag '{rf}'")
                    
                inst = row['instructions']
                steps = [s.strip() for s in inst.split('|') if s.strip()]
                if not (2 <= len(steps) <= 5):
                    record_failure(f"recovery_exercises.csv line {row_idx} ({row['name']}): instruction steps {len(steps)} not in 2..5")
                    
                for col in ['name', 'instructions', 'review_note']:
                    val = row[col]
                    m = MEDICAL_REGEX.search(val)
                    if m:
                        record_failure(f"recovery_exercises.csv line {row_idx} ({row['name']}) col '{col}' contains medical term '{m.group()}': {val}")
                        
        if len(rec_rows) < 40:
            record_failure(f"recovery_exercises.csv total rows {len(rec_rows)} < 40 minimum")
        if rec_mg_counts['full_body'] < 5:
            record_failure(f"recovery_exercises.csv full_body rows {rec_mg_counts['full_body']} < 5 minimum")
        for mg in all_ordered_mg:
            if rec_mg_counts[mg] < 3:
                record_failure(f"recovery_exercises.csv {mg} rows {rec_mg_counts[mg]} < 3 minimum")

    ai_keys_path = os.path.join(GYM_DIR, 'exercise_keys_for_ai.csv')
    if os.path.exists(ai_keys_path):
        with open(ai_keys_path, encoding='utf-8') as f:
            reader = csv.DictReader(f)
            expected_header = ['exercise_key', 'name', 'category', 'muscle_group', 'level', 'equipment', 'is_curated']
            if reader.fieldnames != expected_header:
                record_failure(f"exercise_keys_for_ai.csv header mismatch: got {reader.fieldnames}, expected {expected_header}")
            ai_rows = list(reader)
        if len(ai_rows) != len(gym_rows):
            record_failure(f"exercise_keys_for_ai.csv count ({len(ai_rows)}) does not match gym_exercises.csv ({len(gym_rows)})")
        for idx, (ar, gr) in enumerate(zip(ai_rows, gym_rows)):
            if ar['exercise_key'] != gr['exercise_key']:
                record_failure(f"exercise_keys_for_ai.csv row {idx+1} key '{ar['exercise_key']}' != gym_exercises '{gr['exercise_key']}'")
            if ar.get('is_curated') != gr.get('is_curated'):
                record_failure(f"exercise_keys_for_ai.csv row {idx+1} is_curated '{ar.get('is_curated')}' != gym_exercises '{gr.get('is_curated')}'")

    curated_count = sum(1 for r in gym_rows if r.get('is_curated') == 'TRUE')
    if curated_count < 130:
        record_failure(f"gym_exercises.csv curated staples count {curated_count} < 130 minimum")

    template_path = os.path.join(GYM_DIR, 'custom_plan_template.csv')
    if os.path.exists(template_path):
        with open(template_path, encoding='utf-8') as f:
            reader = csv.DictReader(f)
            expected_header = ['day_number', 'weekday', 'day_label', 'order', 'exercise_key', 'start_weight_kg']
            if reader.fieldnames != expected_header:
                record_failure(f"custom_plan_template.csv header mismatch: got {reader.fieldnames}, expected {expected_header}")
            tmpl_rows = list(reader)
        for r_idx, tr in enumerate(tmpl_rows, start=2):
            k = tr['exercise_key']
            if k not in exercise_keys:
                record_failure(f"custom_plan_template.csv line {r_idx}: exercise_key '{k}' not in gym_exercises.csv")
            sw = tr['start_weight_kg'].strip()
            if sw:
                try:
                    swf = float(sw)
                    if swf < 0 or round(swf * 10) % 25 != 0:
                        record_failure(f"custom_plan_template.csv line {r_idx}: invalid start_weight_kg '{sw}'")
                except ValueError:
                    record_failure(f"custom_plan_template.csv line {r_idx}: invalid start_weight_kg '{sw}'")

    print("\n" + "=" * 70)
    print("VALIDATION SUMMARY")
    print("=" * 70)
    print(f"Total Gym Exercises     : {len(gym_rows)}")
    print(f"Total Recovery Exercises: {len(rec_rows)}")
    print(f"Total Flagged for Review: {flagged_review_count}")
    print(f"Total Failures Found    : {len(FAILURES)}")
    
    if FAILURES:
        print("\nFAILURE DETAILS:")
        for idx, fail in enumerate(FAILURES, 1):
            print(f" {idx}. {fail}")
        print("=" * 70)
        sys.exit(1)
    else:
        print("\nALL ASSERTIONS PASSED! ZERO FAILURES FOUND.")
        print("=" * 70)
        sys.exit(0)

if __name__ == '__main__':
    validate()


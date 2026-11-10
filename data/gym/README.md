# Exercise data

The app reads these files. Load or refresh them in the database with `python -m app.gym.loader`, and check them with `python data/gym/validate_dataset.py`.

| File | What it is |
|---|---|
| `gym_exercises.csv` | The exercise library: 1,275 strength exercises, 21 columns (id, name, category, muscle group, equipment, movement type, load type, level, priority, steps, start weight, level-up weight, GIF flag, default-staple flag). 134 are default staples (`is_curated = TRUE`) used to build plans. |
| `levels.csv` | The four experience levels (Beginner, Little Experienced, Pro, Elite) with the number of exercises per day. |
| `muscle_groups.csv` | The 11 muscle groups and which day (push, pull, legs) each belongs to. |
| `plan_templates_ppl.csv` | The 3-day and 6-day plan layouts. |
| `recovery_exercises.csv` | 44 recovery and stretching moves. |
| `exercise_keys_for_ai.csv` | A short list of exercise keys, used when someone fills in a custom plan with an AI. |
| `custom_plan_template.csv`, `custom_plan_ai_prompt.txt`, `CUSTOM_PLAN_README.md` | The planned custom plan import. |
| `validate_dataset.py` | Checks the data files for consistency. It is run on every push. |

The exercise GIFs are **not** in this repository. Each exercise points to `/static/exercisedb_gifs/<exercise_id>.gif`, and the files are uploaded to the server separately (see `DEPLOY_FREE.md`).

Levels in the files: `easy` is Beginner, `medium` is Little Experienced, `hard` is Pro and `pro` is Elite. Elite has no weight ceilings because it is the top level.

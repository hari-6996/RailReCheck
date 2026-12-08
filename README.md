# RailReCheck

RailReCheck helps an inspector answer three questions. Has this type of finding appeared at the same location before? Which nearby records can one person review on the same visit? Which findings still need follow-up?

This is a local Flask web application for Windows and VS Code. It includes a populated SQLite database, the source photo archive, local model weights for photo detection, surface grading and measurement priority. The interface runs in your browser. The trained models run on your CPU.

For photo inspection from another app or Google Calendar reminders from a saved visit, use the [API setup guide](docs/API_SETUP.md).

## Start on Windows

1. In File Explorer, right-click the project ZIP and choose **Extract All**. Extract into a new folder alongside your earlier project.
2. Open the extracted folder containing `app.py` in VS Code.
3. Double-click **Run_RailReCheck.cmd** in File Explorer. The first run uses your installed Python to set up a virtual environment and install the dependencies. An internet connection is required for that installation. Keep the terminal open.
4. Open **http://127.0.0.1:5050**. To stop the app, press **Ctrl+C** in its terminal.

For a manual start in the VS Code PowerShell terminal, use Python 3.12 on 64-bit Windows. Run these commands from the folder that contains `app.py`.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On the next run you only need the last command. In VS Code, **Python: Select Interpreter** lets you select `.venv\Scripts\python.exe` for the editor. Always extract nested project folders before starting. Keep `data/photos.zip` as a ZIP inside the project.

[Dashboard preview](docs/dashboard.png) · [Visit planner preview](docs/visit-planner.png)

To open the visit assignment screen directly from the project in PowerShell, run `.\.venv\Scripts\python.exe scripts\open_visit_planner.py`. This opens an available example in your browser on a free local port. Keep its terminal open while using the app.

## A three-minute walkthrough

1. **Overview** starts with historical red findings that have an earlier matching observation. Select any finding to open its actual inspection history.
2. Select **Plan a visit → Try an available location**. On a fresh database, record **4** opens at **River section, Line 3, Track 1, km 377.221**. You can also search by section, track and kilometre marker. The page lists **3, 4 and 5** in the 500 m group. Records **10155** and **17495** appear in the earlier-history table. If record 4 has already been assigned, the example button opens a different available record. You can still search for 4 to review the original visit.
3. The location guide expresses km 377.221 as 221 metres past the 377 km marker. Optionally enter a meeting point, then select **Auto-assign visit**. The planner shows the recommended full name and finding count before saving. The 25 fictional engineers are ranked by open visits, then by least recent assignment. **Choose a different engineer** lets you select one yourself. On the visit page, change record **3** to **Follow-up needed**, enter a note, then select **Save record 3**. Each record has its own status. Under **Record photos**, attach a field image you took at that record. On a record’s planning page, **Review archive photos** opens candidate images and their original markings. A reviewer must select their name, record their verification basis and explicitly confirm the same damage before a reference is linked. A reference can be unlinked from its review page.
4. Reopen **Overview** or **Saved visits**. The counts reflect your changes. Select **Export visit report** on Saved visits to download one row per assigned record, including the inspector, example location, meeting point, local assignment time, last review time, priority, status and note.
5. Open **Inspection desk**. Choose one of three sample photos, browse the larger archive, or choose your own track photo. **Scan photo** estimates the top surface’s damage grade on a 0–7 scale and numbers areas to review. The scan saves the grade and the actual crop used to predict it. Archive results compare the automatic highlights with the original markings and point to an area to inspect next. For a field upload, the first numbered area has a plain-language position. **Add severity from an inspection report** saves a documented Minor, Moderate or Severe grade with its source and reviewer. Reopening the same archive image shows its recorded grade. Measurement priority appears separately. When you upload a field photo, **Add readings for this spot** lets you save measured values from that location and see their review priority alongside the image. With a sample, **Compare with source markings** shows the original human annotations. A low score or an empty result needs visual review.
6. Under **Track measurements**, select **Use example** and **Check priority**. Crosslevel, class 5, amplitude 0.90 and length 3 ft gives a **Yellow estimate** with follow-up recommended. The separate example from record 3 gives a **Red estimate** with higher review priority. Readings beyond the observed range show **Priority uncertain**. The original signed amplitude and instrument units matter.

Section names are demo labels. Current session, assignment and review times use the computer’s local time zone. The SQLite view `demo_inspections` exposes a current demo timestamp with each example record. The original dates are used internally for visit grouping and repeat matching.

The archive’s numeric groups have no verified mapping to DIP, SURFACE or XLEVEL in the supplied files. The release starts with zero archive-to-record links. Field evidence is shown only for the record to which it was attached.

The visit counters start at zero. The supplied inspection and photo records are already populated. The field-work history changes only when you assign or review a record.

## Your earlier visits

Your earlier CLI visits are on your own computer. To bring them into a fresh copy, run this before entering new visits. Point the command at the old `outputs` folder containing both `visits.sqlite` and `inspections_clean.csv`. The importer checks each assigned record against its date, position, type, line, track and priority and preserves visit numbers, inspector names and notes.

```powershell
.\.venv\Scripts\python.exe scripts\import_old_visits.py "C:\Users\Harigovind\Downloads\RailReCheck\outputs"
```

## Where the project lives

| Path | What it contains |
| --- | --- |
| `app.py` | Application entry point |
| `src/web.py` | Flask pages, forms, workflows and CSV export |
| `src/store.py` | SQLite access, nearby inspections and recurring findings |
| `src/models.py` | Local measurement and photo inference |
| `templates/`, `static/` | Responsive interface, local font, icons and browser interactions |
| `data/railrecheck.sqlite` | Inspection records, photo index, ground-truth boxes, visits, reviews and new checks |
| `data/geometry_workbooks.zip` | Original workbooks for rebuilding the inspection data |
| `data/photos.zip` | Original photo and label files, served directly from the archive |
| `data/schema.sql` | Full database schema with indexes and foreign keys |
| `models/` | Trained models and evaluation results |
| `scripts/` | Rebuild, training, evaluation, migration and backup commands |
| `tests/test_workflow.py` | Functional tests that use a temporary copy of the database |
| `docs/` | Data and training notes, plus the dashboard preview |

## Back up and test

Visits, notes, uploaded field photos and check results are stored in `data/railrecheck.sqlite`. To create a consistent copy of that database, run the first command below. Choose a new filename for each backup. Keep `data/photos.zip` alongside any restored database.

```powershell
.\.venv\Scripts\python.exe scripts\backup_database.py railrecheck-backup.sqlite
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Use the **Project data** page for the measurements, test results and limits. See [Data and training](docs/DATA_AND_TRAINING.md) to reproduce the models from your archives.

This project is an inspection planning and review prototype using historical data. A qualified inspector must confirm findings and determine any operational action.

### Check a damage level

Open **Inspection desk → Photo review**, choose archive photo **204**, then select **Scan photo**. The result includes a predicted grade, a scale and a thumbnail of the surface used. Every scan also checks for visible rail breaks or sideways shifts. When it flags a spot, an orange outline marks the area to review. Reopening a saved check runs this assessment on the saved photograph. [Alignment model and results](docs/ALIGNMENT.md) A side view such as photo **133** prompts for a clearer view of the running surface. Uploaded photos use the same model. [Automatic surface grades](docs/SURFACE_GRADING.md)

The additional squat-pattern model and its four published examples are available under **Project data → Explore graded examples**. [Squat model and evaluation](docs/RAILHEAD_MODEL.md)

### Train area grades from your inspection archive

Open **Project data → Manage verified area training data**. An inspector verifies a numbered area against field evidence and enters a grade. The page shows how many verified areas belong to training and testing. When all three grades are represented across both sets and at least two training recordings are available, choose **Train and test area model**. Click a numbered area on a checked archive photo or upload to see the resulting estimate when supported. [How the area model works](docs/AREA_GRADES.md)

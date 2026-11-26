# RailReCheck

RailReCheck helps an inspector answer three questions. Has this type of finding appeared at the same location before? Which nearby records can one person review on the same visit? Which findings still need follow-up?

This is a local Flask web application for Windows and VS Code. It includes a populated SQLite database, the source photo archive, two trained models and the code used to build them. The interface runs in your browser. The trained models run on your CPU.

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

[Open the dashboard preview](docs/dashboard.png)

## A three-minute walkthrough

1. **Overview** starts with historical red findings that have an earlier matching observation. Select any finding to open its actual inspection history.
2. For a reproducible example, select **Plan a visit**, enter record **4**, click **Find records**, then open **Record 4**. The page lists **3, 4 and 5** in the 500 m group. Records **10155** and **17495** appear in the earlier-history table.
3. Enter **Arun** and select **Assign 3 findings**. On the visit page, change record **3** to **Follow-up needed**, enter a note, then select **Save record 3**. Each record has its own status. Expand **Field photos** to attach an image you took at that record.
4. Reopen **Overview** or **Saved visits**. The counts reflect your changes. Select **Export visit report** on Saved visits to download one row per assigned record, including the inspector, old inspection date, recorded priority, current status and note.
5. Open **Inspection desk**. Choose one of three sample photos, browse the larger archive, or choose your own track photo. **Check photo** marks possible findings. With a sample, **Compare with source markings** shows the original human annotations. A low score or an empty result needs visual review.
6. Under **Track measurements**, select **Use example** and **Check priority**. Crosslevel, class 5, amplitude 0.90 and length 3 ft returns **Yellow**. The original signed amplitude and instrument units matter.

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

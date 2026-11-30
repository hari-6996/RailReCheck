CREATE TABLE IF NOT EXISTS visit_locations (
    visit INTEGER PRIMARY KEY REFERENCES visits(id) ON DELETE CASCADE,
    anchor_record INTEGER NOT NULL REFERENCES inspections(id),
    landmark TEXT NOT NULL DEFAULT ''
);

-- A current snapshot of the example records. Original dates remain available to the history queries.
CREATE VIEW IF NOT EXISTS demo_inspections AS
SELECT id, line, track, mile, kind, track_class, amplitude, feet, priority,
       CURRENT_TIMESTAMP AS demo_as_of_utc
FROM inspections;

-- Fictional names for the local demo. Visits keep their original inspector text.
CREATE TABLE IF NOT EXISTS engineers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
INSERT OR IGNORE INTO engineers(id,name) VALUES
(1,'Ananya Krishnan Menon'), (2,'Vikram Aditya Narayanan'),
(3,'Meera Lakshmi Nair'), (4,'Arjun Dev Malhotra'),
(5,'Ishita Deepak Kulkarni'), (6,'Rohan Prakash Iyer'),
(7,'Kavya Suresh Rao'), (8,'Siddharth Anand Joshi'),
(9,'Nandini Saroj Mukherjee'), (10,'Aditya Raghav Bhat'),
(11,'Devika Anil Varghese'), (12,'Farhan Reza Siddiqui'),
(13,'Shreya Pranav Deshpande'), (14,'Nikhil Harish Chatterjee'),
(15,'Tanvi Madhav Shah'), (16,'Karthik Venkatesh Pillai'),
(17,'Aparna Rajeev Thomas'), (18,'Manav Kiran Saxena'),
(19,'Zoya Nasreen Qureshi'), (20,'Pranav Vinod Hegde'),
(21,'Ira Sanjay Banerjee'), (22,'Ritvik Mohan Shetty'),
(23,'Aditi Charu Mishra'), (24,'Neel Arvind Mehta'),
(25,'Sahana Pradeep Srinivasan');

CREATE TABLE IF NOT EXISTS record_references (
    record INTEGER NOT NULL REFERENCES inspections(id),
    photo INTEGER NOT NULL REFERENCES photos(id),
    reviewer TEXT NOT NULL,
    basis TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(record,photo)
);

-- Each follow-up reading belongs to the field photo for which it was entered.
CREATE TABLE IF NOT EXISTS photo_readings (
    measurement_check INTEGER PRIMARY KEY REFERENCES checks(id),
    photo_check INTEGER NOT NULL REFERENCES checks(id)
);
CREATE INDEX IF NOT EXISTS readings_by_photo ON photo_readings(photo_check, measurement_check);

CREATE TABLE IF NOT EXISTS photo_severity_reports (
    id INTEGER PRIMARY KEY,
    check_id INTEGER NOT NULL REFERENCES checks(id),
    grade TEXT NOT NULL CHECK(grade IN ('Minor','Moderate','Severe','Withdrawn')),
    source TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS severity_by_check ON photo_severity_reports(check_id,id);
CREATE INDEX IF NOT EXISTS checks_by_archive_photo ON checks(source_photo);

CREATE TABLE IF NOT EXISTS photo_area_reviews (
    id INTEGER PRIMARY KEY,
    check_id INTEGER NOT NULL REFERENCES checks(id) ON DELETE CASCADE,
    area INTEGER NOT NULL CHECK(area >= 0),
    grade TEXT NOT NULL CHECK(grade IN ('Minor','Moderate','Severe','Cannot tell')),
    reviewer TEXT NOT NULL,
    note TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS area_review_by_check ON photo_area_reviews(check_id,area,id);

-- Append-only inspector decisions. A repeated crop of the same photo has one current label.
CREATE TABLE IF NOT EXISTS area_grade_labels (
    id INTEGER PRIMARY KEY,
    sample_key TEXT NOT NULL,
    crop_hash TEXT NOT NULL,
    photo INTEGER NOT NULL REFERENCES photos(id),
    sequence_name TEXT NOT NULL,
    detector_class INTEGER NOT NULL,
    grade TEXT NOT NULL CHECK(grade IN ('Minor','Moderate','Severe','No visible defect','Cannot tell')),
    reviewer TEXT NOT NULL,
    evidence TEXT NOT NULL,
    features BLOB NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS area_grade_latest ON area_grade_labels(sample_key,id);
CREATE TABLE IF NOT EXISTS area_grade_model (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    revision INTEGER NOT NULL,
    report TEXT NOT NULL,
    weights BLOB NOT NULL,
    trained TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

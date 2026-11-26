PRAGMA foreign_keys=ON;
CREATE TABLE inspections (
 id INTEGER PRIMARY KEY, line INTEGER NOT NULL, track INTEGER NOT NULL, mile REAL NOT NULL,
 inspected TEXT NOT NULL, source_defect TEXT, kind TEXT NOT NULL, track_class INTEGER NOT NULL,
 amplitude REAL NOT NULL, feet REAL NOT NULL, priority TEXT NOT NULL CHECK(priority IN ('RED','YEL'))
);
CREATE INDEX site ON inspections(line,track,inspected,mile);
CREATE INDEX history ON inspections(line,track,kind,mile,inspected);
CREATE TABLE photos (
 id INTEGER PRIMARY KEY, member TEXT NOT NULL UNIQUE, split TEXT NOT NULL,
 box_count INTEGER NOT NULL, classes TEXT NOT NULL, file_hash TEXT NOT NULL
);
CREATE INDEX photo_split ON photos(split,id);
CREATE TABLE annotations(photo INTEGER REFERENCES photos(id), class_id INTEGER NOT NULL,
 cx REAL, cy REAL, width REAL, height REAL);
CREATE INDEX boxes ON annotations(photo);
CREATE TABLE visits(id INTEGER PRIMARY KEY, inspector TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE tasks(record INTEGER PRIMARY KEY REFERENCES inspections(id),
 visit INTEGER NOT NULL REFERENCES visits(id), status TEXT NOT NULL DEFAULT 'Assigned'
 CHECK(status IN ('Assigned','Reviewed','Follow-up needed')), note TEXT NOT NULL DEFAULT '',
 version INTEGER NOT NULL DEFAULT 0);
CREATE INDEX visit_tasks ON tasks(visit);
CREATE TABLE reviews(id INTEGER PRIMARY KEY, record INTEGER REFERENCES tasks(record), status TEXT NOT NULL,
 note TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE checks(id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('photo','measurement')),
 created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, source_photo INTEGER REFERENCES photos(id),
 image BLOB, payload TEXT NOT NULL);
CREATE TABLE evidence (
 check_id INTEGER PRIMARY KEY REFERENCES checks(id),
 record INTEGER NOT NULL REFERENCES tasks(record)
);
CREATE INDEX evidence_record ON evidence(record);

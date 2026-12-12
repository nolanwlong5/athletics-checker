-- Why: adds the equipment and rentals tables for the Equipment Rentals
-- page, so rentals are saved in the database instead of disappearing
-- when the page reloads.

-- One row per kind of equipment the gym lends out.
-- quantity is how many the gym owns in total.
CREATE TABLE equipment (
    equipment_id  TEXT     PRIMARY KEY CHECK (equipment_id GLOB 'EQ[0-9][0-9][0-9]'),
    name          TEXT     NOT NULL UNIQUE CHECK (trim(name) <> ''),
    category      TEXT     NOT NULL,
    quantity      INTEGER  NOT NULL CHECK (quantity >= 0)
);

-- One row per rental. return_time is NULL while it's still checked out.
-- Each rental points to a person (who borrowed it) and an equipment item.
CREATE TABLE rentals (
    rental_id      INTEGER  PRIMARY KEY AUTOINCREMENT,
    person_id      TEXT     NOT NULL
                            REFERENCES people (person_id) ON DELETE CASCADE,
    equipment_id   TEXT     NOT NULL
                            REFERENCES equipment (equipment_id),
    quantity       INTEGER  NOT NULL CHECK (quantity > 0),
    checkout_time  TEXT     NOT NULL,
    return_time    TEXT,
    CHECK (return_time IS NULL OR return_time >= checkout_time)
);

CREATE INDEX rentals_open ON rentals (equipment_id) WHERE return_time IS NULL;
CREATE INDEX rentals_by_person ON rentals (person_id);

-- How many of each item are available right now.
-- Available isn't stored anywhere: it's quantity minus whatever is
-- out on open rentals, so it can never get out of sync.
CREATE VIEW equipment_status AS
SELECT
    e.equipment_id,
    e.name,
    e.category,
    e.quantity,
    e.quantity - COALESCE(SUM(r.quantity), 0) AS available
FROM equipment e
LEFT JOIN rentals r
       ON r.equipment_id = e.equipment_id
      AND r.return_time IS NULL
GROUP BY e.equipment_id, e.name, e.category, e.quantity;

-- Starting inventory (the same items Tony's page started with).
INSERT INTO equipment (equipment_id, name, category, quantity) VALUES
    ('EQ001', 'Lacrosse Stick',  'Sports Equipment',  10),
    ('EQ002', 'Basketball',      'Sports Equipment',  12),
    ('EQ003', 'Soccer Ball',     'Sports Equipment',  15),
    ('EQ004', 'Resistance Band', 'Fitness Equipment',  8),
    ('EQ005', 'Yoga Mat',        'Fitness Equipment', 20);

# ERD: DeVries Gym database

Paste the code block below into https://mermaid.live to draw it.

```mermaid
erDiagram
    PEOPLE ||--o| WAIVERS : "signs (0 or 1)"
    PEOPLE ||--o{ VISITS : "makes (0 or many)"
    PEOPLE ||--o{ RENTALS : "borrows (0 or many)"
    EQUIPMENT ||--o{ RENTALS : "is rented in (0 or many)"

    PEOPLE {
        TEXT person_id PK "ID number, digits only"
        TEXT name "NOT NULL"
        TEXT role "Student, Faculty or Guest"
    }

    WAIVERS {
        INTEGER waiver_id PK
        TEXT person_id FK "UNIQUE, references PEOPLE"
        TEXT signed_date "blank if from the old sheet"
    }

    VISITS {
        INTEGER visit_id PK "checkin_id from the sheet"
        TEXT person_id FK "references PEOPLE"
        TEXT check_in_time "YYYY-MM-DD HH:MM:SS"
        TEXT check_out_time "NULL while inside"
        INTEGER auto_closed "1 = no check-out recorded"
    }

    EQUIPMENT {
        TEXT equipment_id PK "EQ001, EQ002, ..."
        TEXT name "NOT NULL, UNIQUE"
        TEXT category
        INTEGER quantity "how many the gym owns"
    }

    RENTALS {
        INTEGER rental_id PK
        TEXT person_id FK "references PEOPLE"
        TEXT equipment_id FK "references EQUIPMENT"
        INTEGER quantity "more than 0"
        TEXT checkout_time "YYYY-MM-DD HH:MM:SS"
        TEXT return_time "NULL while checked out"
    }
```

## How to read it

- **people** is the center. Every waiver and every visit points back to
  one person through `person_id` (a foreign key).
- **people → waivers is one-to-zero-or-one.** `UNIQUE` on
  `waivers.person_id` means nobody can have two waivers. A person with
  no waiver row hasn't signed, which is what the anti join finds.
- **people → visits is one-to-many.** Each check-in adds a row. While
  someone is in the gym, `check_out_time` is empty (NULL). A unique index
  makes sure each person has at most one open visit.
- **rentals connects people and equipment.** Each rental says who
  borrowed what and how many. While it's out, `return_time` is NULL.
  How many of an item are available isn't stored: the
  `equipment_status` view works it out as quantity minus open rentals,
  so it can never get out of sync.

## Why three tables instead of one sheet

The original sign-in sheet repeats the person's name, role and waiver
answer on every check-in. If Maya came 20 times, her name and waiver
status would be typed 20 times and could disagree. Splitting it means
each fact is stored once: who someone is (people), whether they signed
(waivers), and when they came (visits).

## How it connects to the app

| Page | Tables it uses |
|---|---|
| Dashboard | visits + people + waivers (`current_occupancy` view), CTE for Breakdown by Role |
| Gym Roster | people + waivers + visits (`person_summary` view) |
| Check In | visits (INSERT / UPDATE), people + waivers to check first |
| Waiver Management | people LEFT JOIN waivers (anti join) |
| Attendance History | visits JOIN people |
| Equipment Rentals | equipment LEFT JOIN rentals (`equipment_status` view), rentals JOIN people + equipment |
| Our Dataset | every table, plus the raw sheet |

`raw_checkins` is the original sheet loaded as-is. It isn't in the ERD
because the app never joins it; the migrations copy from it into the
three tables.

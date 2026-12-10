"""Create and populate the simulated OLTP database (SQLite) of the garage SaaS.

The data is fake but deliberately contains PII (names, phones, emails, plates)
so the ETL step has something real to strip out.

Run from the project root:
    python -m job.seed_db
"""

import random
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from faker import Faker

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "garage_saas.db"

SEED = 42
NUM_GARAGES = 20
NUM_CUSTOMERS = 600
NUM_VEHICLES = 800
NUM_SERVICE_ORDERS = 1500
HISTORY_DAYS = 365
RECURRING_VEHICLE_SHARE = 0.20  # vehicles that come back with the same issue
RECURRENCE_MAX_GAP_DAYS = 90

# (city, county, plate county code, weight)
LOCATIONS: list[tuple[str, str, str, int]] = [
    ("Dublin", "Dublin", "D", 30),
    ("Cork", "Cork", "C", 15),
    ("Galway", "Galway", "G", 12),
    ("Limerick", "Limerick", "L", 10),
    ("Athlone", "Westmeath", "WH", 6),
    ("Waterford", "Waterford", "W", 6),
    ("Kilkenny", "Kilkenny", "KK", 5),
    ("Sligo", "Sligo", "SO", 4),
    ("Tralee", "Kerry", "KY", 4),
    ("Letterkenny", "Donegal", "DL", 4),
    ("Drogheda", "Louth", "LH", 4),
]

# (make, model, weight) - uneven on purpose: rare models fall below k-anonymity.
CATALOG: list[tuple[str, str, int]] = [
    ("Toyota", "Corolla", 14),
    ("Volkswagen", "Golf", 12),
    ("Ford", "Focus", 11),
    ("Hyundai", "Tucson", 9),
    ("Skoda", "Octavia", 9),
    ("Toyota", "Yaris", 7),
    ("Nissan", "Qashqai", 7),
    ("Ford", "Fiesta", 6),
    ("Volkswagen", "Passat", 5),
    ("Kia", "Sportage", 5),
    ("Renault", "Clio", 4),
    ("Peugeot", "308", 3),
    ("BMW", "3 Series", 3),
    ("Audi", "A4", 2),
    ("Mazda", "MX-5", 1),
    ("Tesla", "Model 3", 1),
    ("Alfa Romeo", "Giulia", 1),
]

# issue_category -> (weight, possible service types, min amount EUR, max amount EUR)
ISSUES: dict[str, tuple[int, list[str], int, int]] = {
    "routine_service": (20, ["full service", "interim service", "oil and filter change"], 90, 250),
    "tyres": (14, ["tyre replacement", "puncture repair", "wheel alignment"], 60, 500),
    "brakes": (13, ["brake pads replacement", "brake discs replacement", "brake fluid change"], 120, 600),
    "nct_prep": (10, ["NCT pre-test", "NCT retest repairs"], 80, 300),
    "suspension": (8, ["shock absorber replacement", "control arm replacement", "spring replacement"], 200, 900),
    "electrical": (8, ["battery replacement", "alternator replacement", "wiring diagnosis"], 100, 700),
    "engine": (8, ["engine diagnostics", "timing belt replacement", "head gasket repair"], 150, 2500),
    "exhaust": (6, ["exhaust repair", "DPF cleaning", "catalytic converter replacement"], 100, 1200),
    "cooling": (7, ["radiator replacement", "coolant flush", "water pump replacement"], 100, 800),
    "transmission": (6, ["clutch replacement", "gearbox repair", "transmission fluid change"], 300, 2500),
}

# status -> weight
STATUSES: dict[str, int] = {"completed": 85, "cancelled": 10, "in_progress": 5}

GARAGE_SUFFIXES = ["Motors", "Auto Repairs", "Garage", "Car Care", "Autos", "Service Centre"]

SCHEMA = """
CREATE TABLE garages (
    id            INTEGER PRIMARY KEY,
    business_name TEXT NOT NULL,
    city          TEXT NOT NULL,
    county        TEXT NOT NULL
);

CREATE TABLE customers (
    id        INTEGER PRIMARY KEY,
    full_name TEXT NOT NULL,
    phone     TEXT NOT NULL,
    email     TEXT NOT NULL
);

CREATE TABLE vehicles (
    id            INTEGER PRIMARY KEY,
    customer_id   INTEGER NOT NULL REFERENCES customers (id),
    license_plate TEXT NOT NULL UNIQUE,
    make          TEXT NOT NULL,
    model         TEXT NOT NULL,
    year          INTEGER NOT NULL
);

-- created_at is stored as ISO-8601 text in UTC ('YYYY-MM-DD HH:MM:SS');
-- SQLite has no native timestamp type.
CREATE TABLE service_orders (
    id             INTEGER PRIMARY KEY,
    garage_id      INTEGER NOT NULL REFERENCES garages (id),
    vehicle_id     INTEGER NOT NULL REFERENCES vehicles (id),
    service_type   TEXT NOT NULL,
    issue_category TEXT NOT NULL,
    total_amount   REAL NOT NULL,
    created_at     TEXT NOT NULL,
    status         TEXT NOT NULL CHECK (status IN ('completed', 'cancelled', 'in_progress'))
);
"""

Location = tuple[str, str, str, int]


def pick_location() -> Location:
    """Pick an Irish location, weighted towards bigger cities."""
    return random.choices(LOCATIONS, weights=[loc[3] for loc in LOCATIONS])[0]


def irish_mobile() -> str:
    """Return a fake Irish mobile number, e.g. '087 123 4567'."""
    return f"08{random.choice('35679')} {random.randint(100, 999)} {random.randint(1000, 9999)}"


def irish_plate(year: int, county_code: str) -> str:
    """Return an Irish-style plate, e.g. '241-G-1234' (2013+ plates add a 1/2 half-year digit)."""
    year_part = f"{year % 100:02d}{random.choice('12')}" if year >= 2013 else f"{year % 100:02d}"
    return f"{year_part}-{county_code}-{random.randint(1, 9999)}"


def build_garages(fake: Faker) -> list[tuple[int, str, str, str]]:
    """Generate garage rows: (id, business_name, city, county)."""
    rows = []
    for garage_id in range(1, NUM_GARAGES + 1):
        city, county, _, _ = pick_location()
        name = f"{fake.last_name()} {random.choice(GARAGE_SUFFIXES)}"
        rows.append((garage_id, name, city, county))
    return rows


def build_customers(fake: Faker) -> list[tuple[int, str, str, str]]:
    """Generate customer rows: (id, full_name, phone, email)."""
    return [
        (customer_id, f"{fake.first_name()} {fake.last_name()}", irish_mobile(), fake.email())
        for customer_id in range(1, NUM_CUSTOMERS + 1)
    ]


def build_vehicles(current_year: int) -> list[tuple[int, int, str, str, str, int]]:
    """Generate vehicle rows: (id, customer_id, license_plate, make, model, year).

    Every customer owns at least one vehicle; the remaining vehicles go to random customers.
    """
    owners = list(range(1, NUM_CUSTOMERS + 1))
    owners += random.choices(owners, k=NUM_VEHICLES - NUM_CUSTOMERS)
    weights = [item[2] for item in CATALOG]
    used_plates: set[str] = set()
    rows = []
    for vehicle_id, customer_id in enumerate(owners, start=1):
        make, model, _ = random.choices(CATALOG, weights=weights)[0]
        year = random.randint(2008, current_year)
        county_code = pick_location()[2]
        plate = irish_plate(year, county_code)
        while plate in used_plates:
            plate = irish_plate(year, county_code)
        used_plates.add(plate)
        rows.append((vehicle_id, customer_id, plate, make, model, year))
    return rows


def random_issue() -> str:
    """Pick an issue_category using the weights in ISSUES."""
    categories = list(ISSUES)
    return random.choices(categories, weights=[ISSUES[c][0] for c in categories])[0]


def make_order(vehicle_id: int, issue: str, created_at: datetime) -> dict:
    """Build one service order (without id) for the given vehicle, issue and date."""
    _, service_types, min_amount, max_amount = ISSUES[issue]
    status = random.choices(list(STATUSES), weights=list(STATUSES.values()))[0]
    return {
        "garage_id": random.randint(1, NUM_GARAGES),
        "vehicle_id": vehicle_id,
        "service_type": random.choice(service_types),
        "issue_category": issue,
        "total_amount": round(random.uniform(min_amount, max_amount), 2),
        "created_at": created_at,
        "status": status,
    }


def build_service_orders(vehicle_ids: list[int], anchor: datetime) -> list[tuple]:
    """Generate service orders over the last HISTORY_DAYS before `anchor`.

    About RECURRING_VEHICLE_SHARE of the vehicles get a pair of orders with the same
    issue_category at most RECURRENCE_MAX_GAP_DAYS apart, so the recurrence metric has
    signal. The rest of the orders are random. Rows are sorted by created_at so ids
    follow time.
    """
    orders: list[dict] = []

    recurring = random.sample(vehicle_ids, k=round(len(vehicle_ids) * RECURRING_VEHICLE_SHARE))
    for vehicle_id in recurring:
        issue = random_issue()
        gap = timedelta(days=random.randint(7, RECURRENCE_MAX_GAP_DAYS), seconds=random.randint(0, 86_399))
        first_offset = timedelta(seconds=random.randint(int(gap.total_seconds()), HISTORY_DAYS * 86_400))
        first = anchor - first_offset
        orders.append(make_order(vehicle_id, issue, first))
        orders.append(make_order(vehicle_id, issue, first + gap))

    while len(orders) < NUM_SERVICE_ORDERS:
        created_at = anchor - timedelta(seconds=random.randint(1, HISTORY_DAYS * 86_400))
        orders.append(make_order(random.choice(vehicle_ids), random_issue(), created_at))

    orders.sort(key=lambda order: order["created_at"])
    return [
        (
            order_id,
            o["garage_id"],
            o["vehicle_id"],
            o["service_type"],
            o["issue_category"],
            o["total_amount"],
            o["created_at"].strftime("%Y-%m-%d %H:%M:%S"),
            o["status"],
        )
        for order_id, o in enumerate(orders, start=1)
    ]


def write_database(db_path: Path, garages: list, customers: list, vehicles: list, orders: list) -> None:
    """Recreate the SQLite file from scratch and insert all rows."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.unlink(missing_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.executescript(SCHEMA)
        conn.executemany("INSERT INTO garages VALUES (?, ?, ?, ?)", garages)
        conn.executemany("INSERT INTO customers VALUES (?, ?, ?, ?)", customers)
        conn.executemany("INSERT INTO vehicles VALUES (?, ?, ?, ?, ?, ?)", vehicles)
        conn.executemany("INSERT INTO service_orders VALUES (?, ?, ?, ?, ?, ?, ?, ?)", orders)
    conn.close()


def display_path(path: Path) -> Path:
    """Show paths inside the project relative to its root; others as they are."""
    try:
        return path.relative_to(PROJECT_ROOT)
    except ValueError:
        return path


def main(db_path: Path = DB_PATH) -> None:
    """Seed the database with reproducible fake data (tests pass a temporary db_path)."""
    random.seed(SEED)
    Faker.seed(SEED)
    fake = Faker("en_IE")

    # Anchor on today's date (midnight UTC), not the current time: running the script
    # twice on the same day produces an identical database.
    anchor = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)

    garages = build_garages(fake)
    customers = build_customers(fake)
    vehicles = build_vehicles(anchor.year)
    orders = build_service_orders([v[0] for v in vehicles], anchor)

    write_database(db_path, garages, customers, vehicles, orders)
    print(
        f"Seeded {display_path(db_path)}:{len(garages)} garages, {len(customers)} customers, "
        f"{len(vehicles)} vehicles, {len(orders)} service orders "
        f"({orders[0][6][:10]} -> {orders[-1][6][:10]})"
    )


if __name__ == "__main__":
    main()

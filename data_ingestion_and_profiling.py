
from collections import Counter

import csv

from datetime import datetime

import json

import math

from pathlib import Path

import re

import xml.etree.ElementTree as ET

BASE = Path(__file__).resolve().parent

# use the revised synthetic snapshot; keep original raw files unchanged.
# run prepare_admission_types.py first to recreate this source.
RAW = BASE / "uncleaned data" / "raw_with_admission_types"

OUTPUT = BASE / "task1_output"

"""describes where each source is and how its date are written"""

SOURCES = {

    "A": ("Source_A_North_America_Canada_TXT", "%Y-%m-%d"),

    "B": ("Source_B_Europe_Germany_CSV", "%d.%m.%Y"),

    "C": ("Source_C_Asia_Japan_XML", "%Y/%m/%d"),

    "D": ("Source_D_Africa_South_Africa_JSON", "%d/%m/%Y"),

}

"""describes where each source is and how its date are written"""

def log_error(log, source, path, location, reason, raw=None):

    log.write(json.dumps({"source": source, "file": str(path), "location": location,

                          "reason": str(reason), "raw": raw}, ensure_ascii=False) + "\n")

"""load table"""

def load_table(path, delimiter, source, log):



    rows, locations, fields = [], [], []



    rejected, complete = 0, True

    try:



        with path.open(encoding="utf-8-sig", newline="") as file:

            reader = csv.reader(file, delimiter=delimiter, strict=True)





            fields = next(reader, [])



            if not fields or any(not f.strip() for f in fields) or len(set(fields)) != len(fields):

                raise ValueError("Missing, blank or duplicate headers")

            for row in reader:



                if len(row) != len(fields):

                    rejected += 1



                    log_error(log, source, path, reader.line_num,

                              f"Expected {len(fields)} fields; got {len(row)}", row)

                else:





                    rows.append(dict(zip(fields, row)))

                    locations.append(f"ending at line {reader.line_num}")



    except (OSError, UnicodeError, csv.Error, ValueError) as error:



        complete = False



        log_error(log, source, path, "file / unread remainder", error)

    return rows, locations, fields, rejected, complete

# reject duplicate json keys to avoid silent overwrites.

def unique_keys(pairs):

    """reject duplicate json keys to prevent silent overwrites."""

    result = {}

    for key, value in pairs:

        if key in result:

            raise ValueError(f"Duplicate JSON key: {key}")

        result[key] = value

    return result

# reject non-standard json numbers such as nan.

def reject_constant(value):

    raise ValueError(f"Invalid JSON constant: {value}")



def load_nested(path, source, log):


    tables = {}

    try:

        if source == "C":


            root = ET.parse(path).getroot()


            if root.tag != "hospital_dataset":
                raise ValueError("Expected hospital_dataset root")



            groups = [(group.tag, list(group)) for group in root]


        else:


            with path.open(encoding="utf-8-sig") as file:



                document = json.load(file, object_pairs_hook=unique_keys,
                                     parse_constant=reject_constant)



            if not isinstance(document, dict) or not isinstance(document.get("entities"), dict):
                raise ValueError("Expected an entities object")



            groups = list(document["entities"].items())


        for entity, records in groups:



            if entity in tables or not isinstance(records, list):
                raise ValueError(f"Repeated entity or invalid entity list: {entity}")



            rows, locations, rejected = [], [], 0


            for index, record in enumerate(records):



                location = f"{entity}[{index}]"



                original = ET.tostring(record, encoding="unicode") if source == "C" else record


                if source == "C":



                    keys = [child.tag for child in record]

# reject xml records with invalid tags, attributes, duplicate fields, or nested content.
                    valid = (record.tag == "record" and not record.attrib
                             and len(keys) == len(set(keys))
                             and all(not len(child) and not child.attrib for child in record))




                    record = {child.tag: child.text for child in record} if valid else None

# require flat records with scalar fields in both formats.



                if (not isinstance(record, dict) or not record
                        or any(isinstance(v, (dict, list)) for v in record.values())):


                    rejected += 1



                    log_error(log, source, path, location,
                              "Expected scalar record fields", original)

                else:


                    rows.append(record)


                    locations.append(location)



            fields = list(dict.fromkeys(key for row in rows for key in row))



            tables[entity] = (rows, locations, fields, rejected, True)



    except (OSError, UnicodeError, ValueError, ET.ParseError) as error:


        log_error(log, source, path, "file", error)


        return {}


    return tables


def field_name(field):

    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", field).lower()


def missing(value, field):

# source documentation defines these missing markers; literal "none" in allergy/medication text is preserved.

    tokens = {"", "NULL", "N/A", "NAN", "NA", "K.A.", "未記録", "-"}

    return value is None or (isinstance(value, str) and value.strip().upper() in tokens)


def numeric(value):

    try:

        return not isinstance(value, bool) and math.isfinite(float(value))

    except (TypeError, ValueError, OverflowError):

        return False


def parses(value, pattern):

    try:

        datetime.strptime(str(value).strip(), pattern)

        return True

    except ValueError:

        return False


def infer_type(field, values, date_format):

    if not values:

        return "unknown (all missing)"

    name = field_name(field)

    if (name.endswith(("_id", "_nr", "_number")) or "code" in name

            or name in {"icd9", "room", "ward"}):

        return "identifier/code (keep as string)"

    if all(isinstance(v, bool) for v in values):

        return "boolean"

    if all(parses(v, date_format) for v in values):

        return "date"

# check german time fields before numeric inference to preserve values such as "08.00".

    if name.endswith("_time"):

        patterns = ("%H.%M", "%H.%M.%S") if date_format == "%d.%m.%Y" else ("%H:%M", "%H:%M:%S")

        return "time" if all(any(parses(v, pattern) for pattern in patterns) for v in values) else "text or mixed values"

    if all(numeric(v) for v in values):

        return "integer" if all(float(v).is_integer() for v in values) else "decimal"

    return "text or mixed values"


def invalid_reason(field, value, row, date_format):

    name = field_name(field)

    if name.endswith("_date") or name in {"date_of_birth", "date_of_death", "aufnahme_datum", "follow_up_appointment"}:

        if not parses(value, date_format):

            return f"Invalid date; expected {date_format}"

    elif name.endswith("_time"):

# validate source time notation without changing the raw value.
        patterns = ("%H.%M", "%H.%M.%S") if date_format == "%d.%m.%Y" else ("%H:%M", "%H:%M:%S")

        if not any(parses(value, f) for f in patterns):

            return "Invalid time"

    elif name in {"body_temperature", "body_temp", "temp_reading"}:

        unit = next((v for k, v in row.items() if field_name(k) == "temperature_unit"), "")

        limits = {"C": (25, 45), "F": (77, 113)}.get(str(unit).strip().upper())

        if not numeric(value) or not limits or not limits[0] <= float(value) <= limits[1]:

            return "Invalid temperature (screening: 25-45 C or 77-113 F)"

    elif name in {"oxygen_saturation", "pain_level", "heart_rate", "respiratory_rate"}:

        low, high = {"oxygen_saturation": (0, 100), "pain_level": (0, 10),

                     "heart_rate": (1, 300), "respiratory_rate": (1, 100)}[name]

        if not numeric(value) or not low <= float(value) <= high:

            return f"Invalid numeric value; screening range {low}-{high}"

    return ""


def save_csv(name, rows, columns):

    with (OUTPUT / name).open("w", encoding="utf-8-sig", newline="") as file:

        writer = csv.DictWriter(file, fieldnames=columns)

        writer.writeheader()

        writer.writerows(rows)





def main():

    OUTPUT.mkdir(exist_ok=True)

    data, counts, profiles, issues = {}, [], [], []

    with (OUTPUT / "ingestion_errors.jsonl").open("w", encoding="utf-8") as log:

        for source, (folder, date_format) in SOURCES.items():

            directory = RAW / folder

            if source in {"A", "B"}:

                extension, delimiter = ("txt", "|") if source == "A" else ("csv", ",")

                files = sorted(directory.glob(f"*.{extension}"))

                if not files:

                    log_error(log, source, directory, "folder", "No input files found")

                tables = {p.stem: load_table(p, delimiter, source, log) for p in files}

            else:

                path = directory / ("hospital.xml" if source == "C" else "hospital.json")

                tables = load_nested(path, source, log)

            data[source] = {}

            for entity, (rows, locations, fields, rejected, complete) in tables.items():

                data[source][entity] = rows

                duplicates = Counter(json.dumps(r, sort_keys=True, ensure_ascii=False) for r in rows)

                counts.append({"source": source, "entity": entity, "records": len(rows),

                               "exact_duplicate_extras": sum(n - 1 for n in duplicates.values()),

                               "rejected_malformed": rejected, "read_complete": complete})

                for field in fields:

                    values = [row.get(field) for row in rows]

                    present = [v for v in values if not missing(v, field)]

                    profiles.append({"source": source, "entity": entity, "field": field,

                                     "inferred_type": infer_type(field, present, date_format),

                                     "missing_count": len(values) - len(present),

                                     "examples": json.dumps(list(dict.fromkeys(present))[:3], ensure_ascii=False)})

                    for index, value in enumerate(values):

                        if missing(value, field):

                            continue

                        reason = invalid_reason(field, value, rows[index], date_format)

                        if isinstance(value, str) and value != value.strip():

                            reason += "; Leading/trailing whitespace"

                        if reason:

                            issues.append({"source": source, "entity": entity, "location": locations[index],

                                           "field": field, "value": value, "reason": reason})


    save_csv("entity_profile.csv", counts, ["source", "entity", "records", "exact_duplicate_extras", "rejected_malformed", "read_complete"])

    save_csv("field_profile.csv", profiles, ["source", "entity", "field", "inferred_type", "missing_count", "examples"])

    save_csv("quality_issues.csv", issues, ["source", "entity", "location", "field", "value", "reason"])



    return data


if __name__ == "__main__":

    data = main()

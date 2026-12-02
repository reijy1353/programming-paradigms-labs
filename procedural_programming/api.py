"""
Lab 2 (procedural paradigm): working with an external application through its API

External application: the university schedule site orar.usarb.md, opened in Google Chrome.
The program controls Chrome and calls the site's API (/api/getGroups and /api/getlessons)
from inside it, the same way the site's own page does. Chrome can be closed at any time,
the program keeps running (saved results can still be opened).

Requirements (pip install undetected-chromedriver selenium) + Google Chrome
"""

import json
import os
from datetime import date

import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

MAIN_URL = "https://orar.usarb.md"

# Saved results go next to this file, in the saved_schedules folder
SAVE_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "saved_schedules")

DAY_NAMES = {
    1: "Monday",
    2: "Tuesday",
    3: "Wednesday",
    4: "Thursday",
    5: "Friday",
    6: "Saturday",
}

# Lessons: the first starts at 8:00, a lesson lasts 90 min, a lesson + break is 105 min
FIRST_LESSON_MINUTE = 8 * 60
LESSON_LENGTH = 90
LESSON_STEP = 105
MAX_LESSONS_PER_DAY = 7

# JavaScript run inside Chrome: POST the data to the API and give back the answer
FETCH_SCRIPT = """
const url = arguments[0];
const payload = arguments[1];
const done = arguments[arguments.length - 1];
fetch(url, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(payload),
})
    .then(response => response.text().then(text => done({status: response.status, body: text})))
    .catch(error => done({status: 0, body: String(error)}));
"""

# Global state of the program
driver = None  # the Chrome window (None when Chrome is closed)
csrf_token = None  # the security token the API asks for
groups_cache = []  # the list of groups, downloaded only once
last_result = None  # the last result received from the API (for saving)


# Connection (external application)
def start_chrome():
    """Start Chrome; if the driver doesn't fit the installed Chrome, retry with its version"""
    try:
        return uc.Chrome(options=uc.ChromeOptions())
    except Exception as error:
        # The error says "Current browser version is 155.0.8059.85"
        message = str(error)
        marker = "Current browser version is "
        if marker not in message:
            raise

        version = message.split(marker)[1].split(".")[0]
        print("Getting the driver for Chrome", version, "...")
        return uc.Chrome(options=uc.ChromeOptions(), version_main=int(version))


def open_chrome():
    """Open Chrome on the schedule site and take the security token from the page"""
    global driver, csrf_token

    if driver is not None:
        print("Chrome is already open.")
        return

    print("Opening Chrome...")
    driver = start_chrome()
    driver.set_script_timeout(30)
    driver.get(MAIN_URL)

    # Wait until the page has the token (the site checks the browser first)
    WebDriverWait(driver, 20).until(
        EC.presence_of_element_located((By.CSS_SELECTOR, "meta[name=csrf-token]"))
    )
    csrf_token = driver.execute_script(
        "return document.querySelector('meta[name=csrf-token]').content"
    )

    print("Connected to", MAIN_URL)


def close_chrome():
    """Close Chrome; the program keeps running"""
    global driver, csrf_token

    if driver is None:
        print("Chrome is not open.")
        return

    driver.quit()
    driver = None
    csrf_token = None
    print("Chrome was closed. The program is still running :)")


def is_connected():
    """Check that Chrome is open and connected to the site"""
    if driver is None or csrf_token is None:
        print("Chrome is not connected, choose option 1 first.")
        return False
    return True


def send_api_request(endpoint, data):
    """Send data to an API function of the site (through Chrome) and return the answer"""
    payload = {"_csrf": csrf_token}
    payload.update(data)

    answer = driver.execute_async_script(FETCH_SCRIPT, "/api/" + endpoint, payload)

    if answer["status"] == 0:
        raise RuntimeError("No connection to the site: " + answer["body"])
    if answer["status"] in (401, 403, 419):
        raise RuntimeError(
            "The site refused the request (session expired). Reopen Chrome (8, then 1)."
        )
    if answer["status"] != 200:
        raise RuntimeError("The API answered with the error code " + str(answer["status"]))

    return json.loads(answer["body"])


# Reading information from the API
def get_groups():
    """Get the list of all the groups (API function getGroups)"""
    global groups_cache

    if len(groups_cache) == 0:
        groups_cache = send_api_request("getGroups", {})

    return groups_cache


def find_group_id(group_name):
    """Find the ID of a group by its name (IT21Z, it21z...)"""
    for group in get_groups():
        if group["Denumire"].lower() == group_name.lower():
            return group["Id"], group["Denumire"]

    return None, None


def get_week_lessons(group_name, week, semester):
    """Get the lessons of a group in a week (API function getlessons)"""
    group_id, real_name = find_group_id(group_name)
    if group_id is None:
        raise ValueError("The group " + group_name + " does not exist.")

    answer = send_api_request(
        "getlessons",
        {
            "gr": group_id,
            "sem": semester,
            "day": 7,
            "week": week,
            "grName": real_name,
        },
    )

    # With no lessons the API answers [[]] instead of {"week": [...]}
    if not isinstance(answer, dict):
        return []

    lessons = []
    for lesson in answer.get("week") or []:
        lessons.append(
            {
                "day": int(lesson["day_number"]),
                "nr": int(lesson["cours_nr"]),
                "name": lesson["cours_name"],
                "type": lesson["cours_type"],
                "office": lesson["cours_office"],
                "teacher": lesson["teacher_name"],
            }
        )

    lessons.sort(key=lambda lesson: (lesson["day"], lesson["nr"]))
    return lessons


# Helpers
def current_week():
    """Number of the university week today (week 1 starts on the Monday of September 1)"""
    today = date.today()
    year = today.year if today.month >= 9 else today.year - 1

    september_first = date(year, 9, 1)
    first_monday = date.fromordinal(september_first.toordinal() - september_first.weekday())

    # On Sunday show the next week already
    week = (today - first_monday).days // 7 + 1
    if today.weekday() == 6:
        week += 1
    return week


def current_semester():
    """Semester 1 from September to January, semester 2 after that"""
    month = date.today().month
    if month >= 9 or month == 1:
        return 1
    return 2


def lesson_time(nr):
    """Start and end time of the lesson number nr, as text (8:00-9:30)"""
    start = FIRST_LESSON_MINUTE + (nr - 1) * LESSON_STEP
    end = start + LESSON_LENGTH
    return "%d:%02d-%d:%02d" % (start // 60, start % 60, end // 60, end % 60)


def read_number(message, default):
    """Read a whole number from the keyboard, Enter keeps the default value"""
    text = input(message + " [" + str(default) + "]: ").strip()
    if text == "":
        return default
    if not text.isdigit():
        print("That's not a number, using", default)
        return default
    return int(text)


def read_text(message):
    """Read a text that can't be empty"""
    text = ""
    while text == "":
        text = input(message + ": ").strip()
    return text


def remember_result(title, lines, data):
    """Keep the last result so it can be saved, and print it"""
    global last_result

    last_result = {"title": title, "lines": lines, "data": data}

    print()
    print(title)
    print()
    for line in lines:
        print(line)


def lessons_to_lines(lessons):
    """Turn a list of lessons into text lines, grouped by day"""
    if len(lessons) == 0:
        return ["No lessons this week :D"]

    lines = []
    current_day = None
    for lesson in lessons:
        if lesson["day"] != current_day:
            current_day = lesson["day"]
            if len(lines) > 0:
                lines.append("")
            lines.append(DAY_NAMES.get(current_day, "Day " + str(current_day)))
        lines.append(
            "  %d. %s  %s (%s) - room %s, %s"
            % (
                lesson["nr"],
                lesson_time(lesson["nr"]),
                lesson["name"],
                lesson["type"],
                lesson["office"],
                lesson["teacher"],
            )
        )
    return lines


# Operation 1: search the groups
def operation_search_groups():
    """Show the groups whose name contains a text (IT, MI2...)"""
    if not is_connected():
        return

    text = read_text("Part of the group name").lower()

    found = []
    for group in get_groups():
        if text in group["Denumire"].lower():
            found.append(group["Denumire"])

    found.sort()
    if len(found) == 0:
        lines = ["No group found."]
    else:
        lines = ["Found " + str(len(found)) + " groups:", ", ".join(found)]

    remember_result("Groups containing '" + text + "'", lines, found)


# Operation 2: the schedule of a week
def operation_week_schedule():
    """Show the schedule of a group in a week"""
    if not is_connected():
        return

    group_name = read_text("Group (e.g. IT21Z)")
    week = read_number("Week", current_week())
    semester = read_number("Semester", current_semester())

    lessons = get_week_lessons(group_name, week, semester)
    title = "Schedule of %s, week %d (semester %d)" % (group_name.upper(), week, semester)
    remember_result(title, lessons_to_lines(lessons), lessons)


# Operation 3: statistics of the subjects
def operation_subject_statistics():
    """Count the lessons of each subject (lectures, labs...) in a range of weeks"""
    if not is_connected():
        return

    group_name = read_text("Group (e.g. IT21Z)")
    first_week = read_number("From week", current_week())
    last_week = read_number("To week", first_week + 3)
    semester = read_number("Semester", current_semester())

    if last_week < first_week:
        print("The last week is before the first one.")
        return

    # subject -> {lesson type -> number of lessons}
    statistics = {}
    total = 0
    for week in range(first_week, last_week + 1):
        print("  downloading week", week, "...")
        for lesson in get_week_lessons(group_name, week, semester):
            types = statistics.setdefault(lesson["name"], {})
            types[lesson["type"]] = types.get(lesson["type"], 0) + 1
            total += 1

    lines = ["Total lessons: " + str(total)]
    for subject in sorted(statistics):
        types = statistics[subject]
        details = ", ".join(t + ": " + str(types[t]) for t in sorted(types))
        lines.append("  %s - %d (%s)" % (subject, sum(types.values()), details))

    title = "Subjects of %s, weeks %d-%d" % (group_name.upper(), first_week, last_week)
    remember_result(title, lines, statistics)


# Operation 4: common free time of two groups
def operation_common_free_time():
    """Find the lessons when two groups are both free in a week"""
    if not is_connected():
        return

    first_group = read_text("First group")
    second_group = read_text("Second group")
    week = read_number("Week", current_week())
    semester = read_number("Semester", current_semester())

    # The busy (day, lesson number) pairs of both groups
    busy = set()
    for group_name in (first_group, second_group):
        for lesson in get_week_lessons(group_name, week, semester):
            busy.add((lesson["day"], lesson["nr"]))

    lines = []
    free = {}
    for day in DAY_NAMES:
        free_lessons = []
        for nr in range(1, MAX_LESSONS_PER_DAY + 1):
            if (day, nr) not in busy:
                free_lessons.append(nr)
        free[DAY_NAMES[day]] = free_lessons

        if len(free_lessons) == MAX_LESSONS_PER_DAY:
            lines.append(DAY_NAMES[day] + ": free all day")
        elif len(free_lessons) == 0:
            lines.append(DAY_NAMES[day] + ": no common free time")
        else:
            times = [str(nr) + " (" + lesson_time(nr) + ")" for nr in free_lessons]
            lines.append(DAY_NAMES[day] + ": " + ", ".join(times))

    title = "Common free time of %s and %s, week %d" % (
        first_group.upper(),
        second_group.upper(),
        week,
    )
    remember_result(title, lines, free)


# Saving and opening
def save_last_result():
    """Save the last result received from the API into a JSON file"""
    if last_result is None:
        print("Nothing to save yet, get something from the API first.")
        return

    name = read_text("File name (without .json)")
    os.makedirs(SAVE_FOLDER, exist_ok=True)
    path = os.path.join(SAVE_FOLDER, name + ".json")

    with open(path, "w", encoding="utf-8") as file:
        json.dump(last_result, file, ensure_ascii=False, indent=2)

    print("Saved to", path)


def open_saved_result():
    """Show the saved files, open one and print it (works without internet)"""
    global last_result

    if not os.path.isdir(SAVE_FOLDER):
        print("No saved files yet.")
        return

    files = sorted(f for f in os.listdir(SAVE_FOLDER) if f.endswith(".json"))
    if len(files) == 0:
        print("No saved files yet.")
        return

    for index, file_name in enumerate(files, start=1):
        print(" ", index, "-", file_name)

    choice = read_number("File number", 1)
    if choice < 1 or choice > len(files):
        print("There is no file with this number.")
        return

    with open(os.path.join(SAVE_FOLDER, files[choice - 1]), "r", encoding="utf-8") as file:
        saved = json.load(file)

    print("\n(opened from", files[choice - 1] + ")")
    remember_result(saved["title"], saved["lines"], saved["data"])


# Menu
def print_menu():
    """Print the options of the program"""
    chrome_state = "open" if driver is not None else "closed"
    print()
    print("USARB schedule (API) | Chrome:", chrome_state)
    print("1. Open Chrome and connect to orar.usarb.md")
    print("2. Search groups")
    print("3. Schedule of a group for a week")
    print("4. Subject statistics for a range of weeks")
    print("5. Common free time of two groups")
    print("6. Save the last result to JSON")
    print("7. Open a saved result")
    print("8. Close Chrome (the program keeps running)")
    print("0. Exit")


def main():
    """Read the options in a loop until the user chooses 0"""
    actions = {
        "1": open_chrome,
        "2": operation_search_groups,
        "3": operation_week_schedule,
        "4": operation_subject_statistics,
        "5": operation_common_free_time,
        "6": save_last_result,
        "7": open_saved_result,
        "8": close_chrome,
    }

    while True:
        print_menu()
        choice = input("Option: ").strip()

        if choice == "0":
            break
        if choice not in actions:
            print("There is no such option.")
            continue

        # One failed operation must not stop the program
        try:
            actions[choice]()
        except Exception as error:
            print("Error:", error)

    # Close Chrome on exit if the user forgot to
    if driver is not None:
        close_chrome()
    print("Bye :)")


if __name__ == "__main__":
    main()

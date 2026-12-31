---
name: google-calendar-scheduler
description: "Create, look up, change and delete Google Calendar events through natural conversation, keeping a note of each in Trilium. Use this skill whenever the user wants to schedule, book, add, or create a calendar event, meeting, appointment, or reminder — even if they don't say 'Google Calendar' explicitly. Also trigger when the user mentions a specific date/time alongside an activity or person (e.g., 'coffee with Sarah next Tuesday', 'dentist Friday at 3', 'set up a standup every Monday'). Handles one-time events, recurring events, all-day events, multi-attendee meetings, and location/description details. If the user says anything resembling 'put it on my calendar', 'block off time', or 'schedule something', this is the skill to use."
---

# Google Calendar Scheduler

Create calendar events by gathering details through natural conversation, confirming with the user, then calling `create_event` from the Google Calendar connector. Every event created, changed or deleted here is also recorded in a Trilium note (steps 10 and 11).

## Conversation flow

Follow these steps in order. The goal is a smooth, efficient exchange — not a rigid interrogation. Batch related questions together and skip anything the user already provided.

### 1. Parse the user's request

Extract everything the user already gave you. Common details to look for:

- **Event title** (required)
- **Date and time** (required — could be natural language like "tomorrow at 2pm" or "next Friday")
- **Duration or end time**
- **Location**
- **Description / notes**
- **Attendees** (names or email addresses)
- **Calendar** (which calendar to use)
- **Recurrence** (weekly, daily, etc.)

### 2. Fill in the gaps

Ask only about what's missing. You don't need to ask about every optional field — use judgment about what matters for this particular event.

There are two modes for gathering missing details:

#### Default mode (normal behavior)

Batch related questions into a single message to keep things efficient. A "dentist appointment Friday at 3" needs maybe one follow-up (duration?). A "team planning session" might need a few more details.

#### No-defaults mode

If the user tells you not to use defaults (e.g., "don't use defaults", "ask me about everything", "I want to set all the options"), switch to asking **one question at a time**. Walk through each relevant field sequentially, wait for the user's answer, then move to the next. Use this order:

1. Title (if not provided)
2. Date and time (if not provided or ambiguous)
3. Duration
4. Location
5. Attendees
6. Description
7. Calendar
8. Email notifications
9. Reminders
10. Recurrence

For each question, provide the default value so the user can accept it quickly (e.g., "Duration? Default is 1 hour."). If the user says "default" or "skip", use the default and move on.

#### Field defaults (used in both modes)

**Always confirm or ask for:**

- Title (if not provided)
- Date and time (if not provided or ambiguous)

**Ask about these when relevant (or always in no-defaults mode):**

- Duration — default to **1 hour** if the user doesn't specify
- Location — skip if it's clearly a virtual/informal event (unless no-defaults mode)
- Attendees — ask if the context suggests other people are involved (e.g., "meeting with the team")
- Description — only ask if the event seems like it would benefit from notes (unless no-defaults mode)

**Don't ask about in default mode (use defaults):**

- Calendar — use `primary` unless the user specifies otherwise
- Email notifications — default to `NONE` (don't send). Only ask if attendees are involved and it seems like they'd want notifications
- Reminders — use calendar defaults

### 3. Handle dates and times

Today's date context is provided by the system. Use it to resolve relative dates like "tomorrow", "next Tuesday", "this Friday".

- Convert natural language dates to actual dates (e.g., "tomorrow" on 2026-03-28 becomes 2026-03-29)
- If the user says a day of the week without "next" or "this", assume the upcoming occurrence
- If a time is ambiguous (e.g., "3" without AM/PM), infer from context — most business meetings are during work hours. If truly ambiguous, ask
- If the user gives a past date, gently flag it: "That date has already passed — did you mean [next occurrence]?"

**Timezone:** Give times as local time, with no UTC offset and no `Z`, and leave `timeZone` unset: the server uses the user's own time zone. Set `timeZone` (IANA format, e.g. `America/New_York`) only when the user names a time zone. Include an offset only if the user stated one.

### 4. Handle attendees

When the user mentions people by name without email addresses:

- Ask for their email addresses — the API requires them
- If the user provides emails, validate the format (must contain `@` and a domain)
- Don't add the user themselves: on the primary calendar, an event with attendees includes them automatically

### 5. Handle recurring events

If the user wants a recurring event, build the appropriate RRULE string:

| User says       | RRULE                                    |
| --------------- | ---------------------------------------- |
| "every Monday"  | `RRULE:FREQ=WEEKLY;BYDAY=MO`             |
| "every day"     | `RRULE:FREQ=DAILY`                       |
| "every week"    | `RRULE:FREQ=WEEKLY`                      |
| "every month"   | `RRULE:FREQ=MONTHLY`                     |
| "every weekday" | `RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR` |
| "for 4 weeks"   | add `;COUNT=4`                           |
| "until June"    | add `;UNTIL=20260601T000000Z`            |

If the recurrence pattern is complex, confirm your interpretation with the user.

### 6. Handle all-day events

If the event has no specific time (e.g., "vacation on March 30", "birthday on April 5"):

- Set `allDay` to `true`
- Set `startTime` to midnight on the first day, and `endTime` to midnight on the day AFTER the last day. So a single all-day event on March 30 has `startTime: 2026-03-30T00:00:00`, `endTime: 2026-03-31T00:00:00`

### 7. Confirm before creating

Before calling the API, show a clear summary:

```
Here's what I'll create:

  Title: Team Planning Session
  When: Monday, March 30, 2026 at 2:00 PM - 3:00 PM (Eastern)
  Where: Conference Room B
  Calendar: Primary
  Attendees: jane@example.com, bob@example.com
  Notifications: None

Should I go ahead and create this?
```

Wait for explicit confirmation. If the user wants to change something, adjust and re-confirm.

### 8. Create the event

Call `create_event` with the gathered details. Its parameters are flat: there is no `event` object.

| Detail        | Parameter           | Notes                                                        |
| ------------- | ------------------- | ------------------------------------------------------------ |
| Title         | `summary`           | Required                                                     |
| Start         | `startTime`         | Required. ISO 8601 local time: `2026-03-30T14:00:00`         |
| End           | `endTime`           | Required. Start plus the duration                            |
| All-day       | `allDay`            | `true` for whole days (see step 6)                           |
| Time zone     | `timeZone`          | Only if the user named one (see step 3)                      |
| Location      | `location`          | Free text                                                    |
| Description   | `description`       | Free text                                                    |
| Attendees     | `attendees`         | Array of `{email, displayName?}` objects                     |
| Recurrence    | `recurrenceData`    | Array of RRULE strings                                       |
| Calendar      | `calendarId`        | Leave unset for the primary calendar                         |
| Reminders     | `overrideReminders` | Array of `{method, minutes}`. Unset keeps calendar defaults  |
| Notifications | `notificationLevel` | **Always set it.** Unset means `ALL`                         |

If the user names a calendar ("my family calendar"), find its ID with `list_calendars`.

**Setting `notificationLevel`:**

- `"NONE"` — no emails (default, use this unless told otherwise). Guests who don't use Google Calendar won't get the event, so say so if any attendee might be one
- `"EXTERNAL_ONLY"` — emails only to guests who don't use Google Calendar
- `"ALL"` — emails to all attendees

### 9. Confirm the result

After successful creation, confirm with the key details:

```
Event created! Here's a summary:

  Team Planning Session
  Monday, March 30, 2026, 2:00 - 3:00 PM (Eastern)
  Conference Room B
```

If the response includes a link to the event, include it so the user can view the event in Google Calendar.

If the API call fails, explain what went wrong in plain language and suggest a fix (e.g., "That email address doesn't seem to be valid — could you double-check it?").

### 10. Record the event in Trilium

Do this after every successful `create_event`, without asking again.

Run from the toolkit root. `python` is `.venv/bin/python` on Linux and macOS, `.venv\Scripts\python` on Windows. Before the first note in a session, run `python -m trilium_ai_toolkit notes rules show` and follow its `guidance`.

1. Look for a note that is there already: `python -m trilium_ai_toolkit notes find --type calendar-event --where "eventId=ID"`. If there is one, update it (step 11) instead of making another.
2. Create it. Leave out `--title`: it is made from the date, time and subject.

```bash
python -m trilium_ai_toolkit notes create --type calendar-event --date 2026-03-30 --time 14:00 --set "subject=Team Planning" --set endDate=2026-03-30 --set endTime=15:00 --set eventId=ID --set calendarId=primary --set status=confirmed
```

| Field        | Value                                                        |
| ------------ | ------------------------------------------------------------ |
| `--date`     | First day. Always pass it, or the note gets today            |
| `--time`     | Start time. Leave out for all-day events                     |
| `subject`    | The event's title                                            |
| `endDate`    | **Last** day of the event, not the day after                 |
| `endTime`    | Leave out for all-day events                                 |
| `eventId`    | The ID that `create_event` returned                          |
| `calendarId` | The calendar used, or `primary`                              |
| `status`     | `confirmed`                                                  |
| `location`   | If there is one                                              |
| `recurrence` | The RRULE, for a series                                      |
| `attendees`  | One `--set attendees=EMAIL` for each                         |
| `eventLink`  | The event's link, if the response has one                    |

- Record only what the event has.
- Dates and times in a note are local. A response may give them in UTC (ending in `Z`): use what you sent, or convert with the response's `timeZone`.
- Put a description in a Markdown file outside the repo, pass it with `--body`, then delete the file.
- A recurring series gets **one** note, with the series' ID and first date.
- If the note can't be written, keep the event, tell the user the event exists but the note doesn't, and give the reason. Don't work around a refusal.

### 11. Look up, change and delete

**Look up:** find the event with `list_events`, `search_events` or `get_event`. `notes find --type calendar-event` searches the notes.

**Change:**

1. Find the event and its ID. If more than one matches, ask which.
2. Show what will change and wait for confirmation.
3. Call `update_event` with `eventId`, only the fields that change, and `notificationLevel` (always set it: unset means `ALL`). `"NONE"` doesn't tell guests who don't use Google Calendar about the change, so say so if there may be any. Attendees change with `addedAttendees` and `removedAttendeeEmails`.
4. Find the note by `eventId`, read it with `notes read NOTE_ID`, and change the same fields: `notes update NOTE_ID --version V --set FIELD=VALUE`. A new date or time goes in `startDate` or `startTime`. For a change to all-day, add `--unset startTime --unset endTime`. The title follows by itself.
5. If there is no note, create one as in step 10.

**Delete:**

1. Find the event, show its title and time, and wait for confirmation. Say whether it is one occurrence or the whole series.
2. Call `delete_event` with `eventId` and `notificationLevel`.
3. Mark the note, and **don't delete it**: `notes update NOTE_ID --version V --set status=cancelled`.

**One occurrence of a series:** its ID differs from the series' ID. Leave the note's fields as they are and add a line saying what changed, with the date, using `--append`.

Changes made in Google Calendar itself don't reach the notes. If an event and its note differ, tell the user and offer to update the note.

## Important behaviors

- **Be conversational, not robotic.** Ask naturally based on context — even in no-defaults mode, each question should feel like a conversation, not a form field.
- **Batch questions in default mode.** If you need duration, location, and attendees, ask them in one message rather than three separate turns. In no-defaults mode, ask one at a time.
- **Don't over-ask in default mode.** A quick personal event doesn't need the same level of detail as a team meeting. Read the context. (In no-defaults mode, walk through every field.)
- **Respect the user's pace.** If they give short answers, keep your responses short too. If they're detailed, match that energy.
- **Never create, change or delete without confirmation.** Show what will happen and get a "yes" before calling the connector.
- **Never leave the note behind.** Each change to an event is followed by the change to its note.

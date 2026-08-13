# Ren AI: read-only Google Calendar

Ren can read upcoming events from two optional aliases: `main` and `school`.
The integration uses each calendar's private iCal feed, so it cannot create,
change, delete, accept, or decline events.

## Connect the main calendar

1. Open Google Calendar on a computer.
2. Open **Settings**, choose the calendar under **Settings for my calendars**,
   then select **Integrate calendar**.
3. Copy **Secret address in iCal format**. Treat this link like a password.
4. Double-click `setupCalendar.bat` in the Ren AI folder and paste the link.
   Input is hidden.
5. Restart Ren with `runAI.bat`.

For the second calendar, open a terminal in the Ren AI folder and run:

```bat
setupCalendar.bat --alias school
```

Check setup without showing either secret:

```bat
setupCalendar.bat --status
```

Remove one feed with `setupCalendar.bat --remove` or
`setupCalendar.bat --alias school --remove`, then restart Ren.

The links are stored in Windows Credential Manager as
`RenAI.Calendar.main` and `RenAI.Calendar.school`; they are not written to the
repository or ordinary logs. If a managed work/school account does not show a
Secret address, its Google Workspace administrator may have disabled it.

## Voice examples

- “Ren, what is on my calendar tomorrow?”
- “Ren, search my school calendar for exams in the next 90 days.”
- “Ren, when is my next meeting?”

Calendar event details required for an answer are returned through the MCP
connection to the XiaoZhi cloud conversation.

# LibreLinkUp glucose for DashHub

![DashHub widgets showing LibreLinkUp glucose data](screenshot.png?v=2)

Shows your FreeStyle Libre 2/3 glucose on DashHub screens, straight from
Abbott's LibreLinkUp cloud — no intermediate service.

- Latest value with sensor trend arrow and time of the reading.
- Chart with configurable range (up to 24 h of readings; the extension keeps
  its own history, so the full range works from day one).
- Time in range (24 h / 7 days), estimated HbA1c (GMI), mean and CV.
- Count of hypo and hyperglycemia episodes with the last one of each.

## Setup

1. Enable **LibreLinkUp glucose** in Editor → Extensions.
2. Add the email and password of the account that receives your readings in
   the LibreLinkUp app. Both stay on this PC: the password is a secret
   setting and is never sent to the screens.
3. If the account follows more than one person, set the patient ID
   (optional; by default the first connection is used).
4. Add the widgets from the library: **Chart** (glucose chart tile),
   **Stat** (simple number tile; its *Show* setting picks glucose,
   estimated HbA1c, time in range, hypos or hypers) and **Time in range**
   donut.

The extension polls every 2 minutes while a screen, automation or sequence
uses it, and stays idle otherwise. Tap a tile to refresh now.

## Notes

- Unofficial integration: it signs in to LibreLinkUp emulating the mobile
  app. Abbott periodically blocks old app versions; the extension follows
  the self-updating version list from
  [libre-link-unofficial-api](https://github.com/mikelgmh/libre-link-unofficial-api)
  and retries with newer versions when blocked.
- The HbA1c estimate is the Glucose Management Indicator (GMI =
  3.31 + 0.02392 × mean glucose in mg/dL). It is most meaningful with about
  14 days of readings; the widget shows it with the data it currently has.
- Glucose data never leaves your own network except for thesign-in and
  reading requests to Abbott needed to work.

SetSmith v1.0.5
=============
A focused desktop tool for building Curio set folders.

RUN
---
Double-click run_setsmith.bat.

WHAT'S NEW IN v1.0
------------------
- Remembers the window's last width and height.
- Remembers its last screen position.
- Restores maximized mode when the app was closed maximized.
- Keeps the window reachable if the monitor resolution or layout changes.

WORKFLOW
--------
1. Enter the set details on the left.
2. Choose a set icon.
3. Drag images into the middle panel, or click Add Images.
4. Select an image and edit its name, ID, rarity, description, and enabled state.
5. Ctrl-click cards to select several and use bulk actions.
6. Save a .setsmith project if you want to continue later.
7. Use Open Project or Ctrl+O to reopen that .setsmith file.
8. Click Export Set and choose a destination.

EXPORTED FORMAT
---------------
Set Name/
  set.json
  curios.json
  icon.<original extension>
  images/
    all Curio images

SetSmith automatically keeps set.json "id" and curios.json "set_id" identical.


v1.0.4: The Curio gallery now displays four compact cards per row while retaining the dedicated vertical scrolling canvas.


v1.0.5: Added a dedicated Open Project button, File menu command, and Ctrl+O shortcut for reopening saved .setsmith projects. Import Existing Set remains for exported Curio set folders.

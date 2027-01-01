# Player interface and read-only inspection

[Handbook](README.md) · [Game page](../web/index.html) · [Controls](../web/assets/game.js) · [Dialogue](../web/assets/passages.js) · [HTTP routes](../main.py)

## Reading and testing

The reader links visible entities in recent story passages, inventory and nearby observations to [interactive actions](interactive-actions.md). Highlighting a phrase also offers a contextual menu. **Add action** opens the same controls without a text selection.

The story, character details, known surroundings and pending decisions are available in normal play. The **Testing** switch starts off. It reveals the test start, playtest runner, command shortcuts, stats selector, mechanical feedback and diagnostics. Turning it off restores story input and keeps the current draft. The browser stores this preference separately from the save. Switching modes costs no turn or model call. The switch controls visibility only. The local API still returns the same data.

Select words and choose **Dialogue** to surround them with quotation marks. With no selection it inserts a pair and places the cursor inside. **Enter** adds a line. **Ctrl+Enter** or **Command+Enter** submits the turn.

The narrator is asked to quote direct speech. The reader and playtest log display matched quotes on separate indented lines. Player speech is gold and storyteller speech is teal. The formatter recognises straight and curly pairs, single or double, and guillemets. It treats quoted text as speech, including a quoted inscription. Unquoted speech stays in narration. The browser renders plain text from the transcript, so existing saves use the same layout without a migration.

## Journal

Health and silver stay on the character panel. Choose **Events**, **Inventory** or **Nearby** in the Journal. The left and right arrow keys switch tabs. Collapse the Journal by selecting its heading. The browser remembers this choice. A small count beside the heading indicates changes on the current turn when the Events tab is out of sight. On phones the Journal sits below the action box.

The [event projection](../player_events.py) records a short, public account of each eventful turn in the same transaction as the save. Inventory entries use the final changes after all actions. Discoveries come from newly observed features. Mechanisms contribute their public effects. The Journal omits unchanged attempts, hidden flags and private NPC assessments. The [NPC memory guide](npc-memory.md) explains how visible social reactions qualify.

The game loads roughly five entries, grouped by turn. **Show earlier events** retrieves older groups without loading the whole conversation or diagnostics. The game keeps each turn together and skips quiet turns. Older saves get a one-time index of public changes from their saved turn records. It cannot reconstruct earlier social cues. Journal text never enters model context.

The [Journal controls](../web/assets/journal.js) and [styles](../web/assets/journal.css) are independent of the process backlog. Use a new tab only when there is a player-facing data source for it. Every tab needs an associated panel, an empty state and a renderer.

## Automated playthroughs

Choose **Testing → Playtest** in the header. The runner creates a separate save on Start fresh test. Choose the prison route, copy prompts from the active browser save, or enter one action per line. Copying includes committed player inputs, including direction commands. The narrator can respond differently on each run. Last script restores the last sequence started in this browser.

The page submits one request at a time with a stable request ID. Auto-confirm applies previews only in the test save. A clarification or error pauses the queue. Edit the first remaining line and resume. Blocked story outcomes count as saved turns and are flagged in the log. Pause takes effect after the current request. End test keeps the save. Open test save explicitly switches the main game to that save. Download log exports the normal process backlog.

Keep the tab open. Refreshing or closing it stops the queue, though a request already sent can still finish. Groq runs wait 61 seconds between turns. A short rate limit during a model call can retry that stage twice using the provider delay plus a small margin. Daily limits, long delays and other errors pause the run. The delay is conservative and cannot reserve quota shared by other sessions. Demo runs use a brief delay and no provider calls.

## Why it developed

The HUD became a way to check the narrator against saved values. The cell later required different suggestions and item names that would not reveal undiscovered scenery.

## Current behaviour

The browser remembers a game ID in local storage. New game creates a separate save. The interface reads state for health, money, inventory and location. Turn changes link back to the story. The process backlog also includes unsuccessful attempts.

The game and playtest request a recent view. The story and change log cover up to 12 turns. The process panel shows the four most recent attempts, even for failures that consumed no turn. **Load full story and logs** expands the archive for inspection. The next submission loads a fresh recent view. Exports and prompt import still use complete history.

## Worked example

Turn on **Testing** and choose **Ask about stats** or use an explicit OOC marker. The server can explain the saved health and its last change without generating narration or advancing a turn. A generic in-character question can still take the ordinary story route.

## What to watch when extending it

When adding a change type, update `effectsFor`, the saved delta and the readable log together. Test keyboard use, reload and a pending decision in a browser. The offline Python suite alone does not establish visual correctness.

## Regression check

Run from the project root with the virtual environment active. The dialogue tests use Node's built-in test runner. Playing the game needs only the Python server and a browser.

```sh
python -m unittest -v -k test_ooc_questions_never_generate_or_mutate
python -m unittest -v -k test_reader_assets_are_served
python -m unittest -v test_player_events
node --test web/passages.test.cjs
```

For a browser check, use a temporary demo save. Submit `I whisper, “Wait.”` and check that the words stay in order. Switch Testing on, reload, then turn it off with a draft selected. Check that the text remains, diagnostics disappear and story input is active. Check the same controls at phone width. In a demo inn save, use `I could do with a beer` to verify confirmation works in both modes.

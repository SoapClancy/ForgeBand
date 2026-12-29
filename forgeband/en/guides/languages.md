# languages
A project with an interface is written from its first line as if other languages will come, even if there is only one now. Only if the user says that there will never be another one, leave this out. Read this before you add screens, notifications or exports, and before you decide how data is stored.
1. All text for people goes through the platform's own way to translate, none of it is fixed in the code. Easily missed: buttons, errors, notifications, widgets, exported files and their headings, names of built-in categories and icons, descriptions for screen readers.
2. One sentence is one complete text, with placeholders for what changes. Never build a sentence out of pieces. Leave the order of words and "1 item, 2 items" to the platform, and write placeholders its way.
3. Dates, weekdays, numbers and money are formatted by the system.
4. Data holds identifiers that never change, not the text on the screen. Conditions and tests do not depend on that text either: new wording must not break them.
5. Each text has a note: on which page, when it appears, what the placeholders are. Translating and choosing the wording use it later.
6. Do not fix widths or left and right: translations are often longer, and some languages run from right to left.
7. Before you hand in, look at the changed pages with a pretended translation that makes each text longer or doubles it. What stays the same is fixed in the code; correct what no longer fits too. Say in the note which pages you looked at.
8. Do not translate yet. When the user asks for a language, do that one.
9. In an older project, first count how many texts are fixed in the code and make that a task of its own.

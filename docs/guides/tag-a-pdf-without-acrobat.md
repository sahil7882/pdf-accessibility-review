# How to tag a PDF without Acrobat

This guide takes an untagged PDF to a tagged one with free software that runs on your own computer. You
don't need Adobe Acrobat, an account or an upload. The app proposes the tags, and you check them.

You can follow along with the file used here:
[a two-page course syllabus](../../spikes/samples/syllabus_embedded_untagged.pdf) with headings, a list, a
table and a chart.

**In short:** [install](#1-install-the-app) · [open the PDF](#2-open-your-pdf) ·
[check the tags](#3-check-the-tags) · [export](#4-export-the-tagged-pdf) ·
[listen to it](#5-listen-to-the-result)

## Before you start

Tags are the hidden structure of a PDF: which text is a heading, what is a list, which cells of a table
are headers, what a picture shows, and the order to read it all in. Screen readers depend on them.

- **Do you still have the Word or PowerPoint file?** Then it is usually easier to use headings and alt
  text there, and to save it as a tagged PDF.
- **Is the PDF a scan?** If you can't select words in a PDF viewer, it is one. The app then reads the
  text from the pictures, and you [compare it with the page](#if-the-pdf-is-a-scan) first.
- **Is it tagged already?** The app tells you, and lets you repair its tags or tag it again.

## 1. Install the app

It runs on Windows, Linux, and Macs with Apple silicon and macOS 15 or later. First install
[uv](https://docs.astral.sh/uv/getting-started/installation/), a free tool that installs Python programs.
Then type these commands in a terminal (PowerShell on Windows):

```bash
uv tool install --python 3.12 --torch-backend cpu pdf-accessibility-review
pdf-accessibility-review setup
pdf-accessibility-review serve
```

The last one opens the app in your browser. Next time, you need only that one.

## 2. Open your PDF

Drop the PDF on the page, or press **Choose PDFs**, and then press **Upload and detect**. "Upload" only
goes as far as the app on your own computer. The first PDF takes longer, because the app downloads its
layout models once.

![The Documents page: a place to drop PDFs, and below it a card for each document with its first page, its status and how much of it is checked.](../screenshots/documents.png)

When it is ready, press **Open**. You see the reading order on the left, your page with
numbered boxes in the middle, and the details of the selected box on the right.

## 3. Check the tags

The proposal is a good start, not the answer. **Next to review**, below the page, takes you to each place
where the app has a doubt. The number counts them all: some are decisions, such as a picture without
alternative text, and the export asks before it goes on without them. The others are only worth a check. The
**Export and checks** card on the right counts the two apart. These are the kinds you will meet most.

In a long document, type a page number above the page to go there. **Search text** above the reading order
finds words in the whole document, and the list next to it shows only headings, tables or another type.

To change several elements at once, press **Select several** and tick them in the list. You can then change
their type or language, move them, mark them as checked or remove them in one step.

### If the PDF is a scan

![The text of a scanned page, line by line. Each line has its picture, its text in a field, and a button Right. The line "2.Write a sustained argument" lacks a space; below it stands "Read a second time as: 2. Write", with a link Use this.](../screenshots/scanned-text.png)

Skip this for a PDF with real text. Above each scanned page is a button **Scanned text**. It shows every line
the app has read under its picture. Compare them all: the app is just as sure of its mistakes. Correct a
line where needed and press Enter. That marks it as right and goes to the next one. **Look closely** lists the
lines that were read differently the second time; mistakes are often there, but not only there.

### Heading levels

![The Headings card with the outline of the syllabus: the title is H1, "Course Overview", "Grading", "Weekly Schedule" and "Policies" are H2, and "Learning Outcomes" and the weeks are H3. Below are buttons for H1 to H6 and P.](../screenshots/guide-heading-levels.png)

Headings are how screen reader users find their way through a document. The title is the H1, its sections
are H2, and the parts of a section are H3. Don't skip a level: PDF/UA doesn't allow it, so the export would
close the gap and tell you which headings it changed.

The app proposes a level from how each heading is printed: its size, bold or capital letters, and section
numbers such as "3.2". In the syllabus that is right: "Course Overview", "Grading", "Weekly Schedule" and
"Policies" are H2, and "Learning Outcomes" and the weeks are H3. In other documents some levels will be
wrong, because two headings can look alike and still not belong on the same level. Always check them.

The **Headings** card on the right shows the whole outline. To change one heading, select it and press the
right level. To change several at once, select them in the card, or press a button such as **All H3**, then
press the level.

Sometimes a list item or a sentence is taken for a heading. The card marks the ones that look like it: press
**May not be headings** to select them, take out any that are headings after all, then press **P**.

### Pictures and charts

![The bar chart is selected, and its alternative text is typed in: Bar chart of the grade weights in the table above: essays 20%, midterm 25%, final 30%, participation 25%.](../screenshots/guide-alt-text.png)

Say what the picture tells the reader, in a sentence or two. For a chart, that is usually the numbers or
the trend, not the colours. If a picture tells the reader nothing, such as a border, press
**Mark as decorative**, and screen readers skip it.

### Tables

Select the table and look at the preview. The cells that name the columns must be header cells, because a
screen reader reads them out with each value: "Weight, 20%". Set **Header rows at the top**, and
**Header columns at the left** if the first column names the rows. In the syllabus, one header row is
right.

### Reading order

Follow the numbers on each page. They should go the way you would read it aloud: down the first column,
and then down the second. Drag an element in the list on the left to move it, or use its arrow buttons.

**Read as text**, below the page, shows the whole document the way a screen reader reads it: heading levels,
how long each list is, the headers of each table cell, and the alternative text of pictures. Read it from top to
bottom before you export. What sounds wrong there sounds wrong to a listener too.

![The syllabus as text. It says "heading level 2 Grading", then "table with 5 rows and 3 columns", and reads each row with its headers: "Component: Essays, Weight: 20%, Due: Weeks 4, 8".](../screenshots/read-as-text.png)

### Form fields

A fillable form has a **Form fields** card. A screen reader says a field's name, so "First name" has to be
the name of the box next to it.

![A registration form with its fields outlined. The Form fields card on the right says "14 to check". First name and Last name are marked "Checked by you". Email and Comments have a check mark to press, and the Email field is marked on the page.](../screenshots/form-fields.png)

- The app suggests names from the form itself or from the words next to each field. Press the check mark
  when a name is right, or type a better one. The arrow shows you the field on the page.
- Buttons that answer one question, such as "Yes" and "No", need the question too.
- **Read with** says which paragraph, list or table a field is read with. Change it when a field comes at the wrong
  place in **Read as text**.
- If the PDF is digitally signed, the app says so and asks before it exports: the tagged copy is no longer
  validly signed. Keep the original.

**Read as text** shows what a screen reader will say for each field:

![The form as text. It says "First name, edit, required", then "Last name, edit, required", "Email, edit" and, for the radio buttons, "Meal: Vegetarian, radio button, required".](../screenshots/form-read-as-text.png)

### Headers, footers and language

- Page numbers and repeated headers are skipped, so that they don't interrupt the text. If one says
  something important, such as a contact address, press **Promote** next to it.
- If the PDF doesn't state its language, the app asks you to confirm it. The wrong language makes a screen
  reader pronounce everything wrongly.

Press **Check and go to next** as you go. It counts what you have looked at, and that count is saved in the
finished PDF. Your work is saved as you go, and **Ctrl+Z** (Cmd+Z on a Mac) undoes a step.

## 4. Export the tagged PDF

![The finished review: machine checks passed, 28 of 28 elements checked, a reminder of what machines cannot judge, and the button Download tagged PDF.](../screenshots/guide-export.png)

Press **Export tagged PDF**. The app writes the tags into a copy of your PDF, compares the pages with the
original to prove that nothing on them changed, and tests the copy with
[veraPDF](https://verapdf.org/), a free checker for the PDF/UA-1 accessibility standard. Then press
**Download tagged PDF**. Your original file stays as it was.

**"Machine checks passed" does not mean "accessible".** A program can see that a picture has alt text, but
not whether the text is any good. That is why step 3 matters more than this one.

If a check fails because of a **font**, tags can't fix that. The **Fonts** card says what is wrong. The
usual cure is to export the PDF again from the program that made it, with its fonts embedded.

**Several PDFs at once:** when you have reviewed them, press **Export several** on the Documents page and tick
them. The app leaves out those in which something is still open, such as a picture without a text or a document
nobody has checked, and says why. Finish them, or tick them to export them as they are. You get one ZIP file with the
tagged PDFs and a report for each.

## 5. Listen to the result

Before you publish an important document, listen to it. On Windows, [NVDA](https://www.nvaccess.org/) is a
free screen reader. Open the tagged PDF in the free Adobe Acrobat Reader and press **H** to jump from
heading to heading and **T** to jump to tables. If you can find your way without looking, so can your
readers.

If someone asks what was done, send them the **report**. In the **Report** card, record what you checked
yourself, such as contrast or how the PDF sounds, then press **Download the report**. It lists the changes,
the machine checks, your own checks and what is still open. It opens in any browser, and you can print it.

## If something doesn't work

`pdf-accessibility-review doctor` says what is missing. For anything else,
[report a problem](https://github.com/sahil7882/pdf-accessibility-review/issues), but please don't attach
private documents, since reports are public.

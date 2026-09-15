"""The plan's starter twelve (section 33) as intent examples, for estimating coverage.

This is a stand-in for the Phase 1 CapabilitySpec ``intent.examples``: when the
specs exist, this module should read them instead. Examples are phrased the way a
person actually asks. Similarity to them is an *estimate* of what the capabilities
could handle — uncalibrated until the Phase 1 resolver is measured on a golden set.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class StarterCapability:
    id: str
    capability_class: str
    examples: tuple[str, ...]


STARTER_TWELVE: tuple[StarterCapability, ...] = (
    StarterCapability("doc.convert", "TOOL", (
        "convert this pdf to word",
        "turn the docx into a pdf",
        "convert my powerpoint presentation to pdf",
        "change this excel file to csv",
        "export the document as html",
    )),
    StarterCapability("pdf.extract_text", "TOOL", (
        "extract the text from this pdf",
        "get all the text out of the pdf file",
        "copy the contents of this pdf as plain text",
        "pull the text out of these scanned pdf pages",
    )),
    StarterCapability("pdf.merge_split_rotate", "TOOL", (
        "merge these pdf files into one",
        "split this pdf into separate pages",
        "rotate page 3 of the pdf",
        "remove the last two pages from this pdf",
    )),
    StarterCapability("fs.organise", "ACTION", (
        "organise my downloads folder by file type",
        "move all images into a photos folder",
        "rename these files by their date",
        "sort the files in this folder into subfolders",
    )),
    StarterCapability("fs.search", "TOOL", (
        "find the file I edited yesterday",
        "search my documents for the word invoice",
        "where is the file named report on my computer",
        "find all pdf files in this folder",
    )),
    StarterCapability("app.open", "ACTION", (
        "open this file in excel",
        "launch visual studio code",
        "open the downloads folder in file explorer",
        "open the pdf with the default app",
    )),
    StarterCapability("xlsx.read_write_formula", "ACTION", (
        "add a column with month over month growth in excel",
        "write this table into a spreadsheet",
        "apply a formula to column c of the sheet",
        "read the values from this excel sheet",
    )),
    StarterCapability("docx.create_from_markdown", "TOOL", (
        "turn this markdown into a word document",
        "create a docx file from these notes",
        "make a formatted word document from this text",
    )),
    StarterCapability("web.fetch_clean", "TOOL", (
        "get the text content of this web page",
        "fetch this url and give me the article text",
        "read the page at this link",
        "scrape the text from this website",
    )),
    StarterCapability("project.scaffold_docs", "COMPOSITE", (
        "write a readme for this project",
        "generate documentation for my repository",
        "create a skills.md file for this project",
        "document the architecture of this codebase",
    )),
    StarterCapability("media.convert", "TOOL", (
        "convert this video to mp4",
        "extract the audio from this video",
        "resize this image to 800 pixels wide",
        "convert these png images to jpg",
    )),
    StarterCapability("text.diff_and_merge", "TOOL", (
        "compare these two texts and show the differences",
        "diff these two files",
        "merge the two versions of this document",
        "what changed between these two versions",
    )),
)  # fmt: skip

# Generic requests no starter capability should claim. Used to check thresholds.
NEGATIVE_CONTROLS: tuple[str, ...] = (
    "explain how b-trees work",
    "write a short poem about the monsoon",
    "what is the difference between a list and a tuple in python",
    "help me plan a study schedule for my exams",
    "why does my react component render twice",
    "summarise the history of the roman empire",
    "what should I cook for dinner tonight",
    "debug this segmentation fault in my c program",
)

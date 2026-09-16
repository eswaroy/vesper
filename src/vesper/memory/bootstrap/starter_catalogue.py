"""The plan's starter twelve (section 33) as intent examples, for estimating coverage.

This is a stand-in for the Phase 1 CapabilitySpec ``intent.examples``: when the
specs exist, this module should read them instead. Examples are phrased the way a
person actually asks. Similarity to them is an *estimate* of what the capabilities
could handle — uncalibrated until the Phase 1 resolver is measured on a golden set.

Three of the plan's twelve were swapped on 2026-09-16 for capabilities the bootstrap
analysis found real clusters for. Each swap names its evidence in
``documents/starter-twelve-swaps.md``; swaps change which twelve, never how many.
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
    StarterCapability("code.context_bundle", "TOOL", (
        "collect the python files in this repo into one bundle",
        "put all the source code in this folder into a single file",
        "prepare my project code so I can paste it into a chat",
        "bundle the repository source for review",
        "gather the files this module depends on into one context file",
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
    StarterCapability("notes.compose", "COMPOSITE", (
        "prepare comprehensive notes on gradient boosting and save them",
        "write me a complete notes document about apache spark",
        "make a study notes file for dynamic programming with examples",
        "teach me kafka completely and write it up as notes",
        "prepare a detailed written guide on transformers for me",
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
    StarterCapability("paper.fetch", "TOOL", (
        "download this arxiv paper and pull out its sections",
        "fetch the pdf of this research paper and show its structure",
        "get this ieee paper and extract the abstract and section headings",
        "save this paper to my library and index its sections",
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

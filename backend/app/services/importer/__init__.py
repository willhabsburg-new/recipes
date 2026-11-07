"""Turn web pages, PDFs, Word documents and pasted text into recipe drafts.

The cheapest reliable method wins: structured recipe data embedded in a web page, then
section headings in clean text, and only then a small local AI model (Ollama) for messy
layouts. Nothing is saved here; the draft goes to the editor for review.
"""

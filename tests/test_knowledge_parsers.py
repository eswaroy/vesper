"""P3: formulas survive parsing, passages have types, and equations are never cut."""

from vesper.memory.knowledge import parsers
from vesper.memory.knowledge.parsers import chunk_blocks, math_tokens

TEX = r"""
\documentclass{article}
\newtheorem{thm}{Theorem}
\newtheorem{defn}{Definition}
\title{Variational Bounds}
\author{A. Author}
\begin{document}
\maketitle
% a comment that must vanish
\section{Background}
We fit a model by maximising the evidence.
\begin{defn}[ELBO]
The \textbf{evidence lower bound} is
\begin{equation}
\mathcal{L} = \mathbb{E}_{q}[\log p(x,z) - \log q(z)]
\end{equation}
\label{def:elbo}
\end{defn}
\section{Results}
\begin{thm}
For every $q$ we have $\log p(x) \geq \mathcal{L}$.
\end{thm}
\begin{proof}
Apply Jensen's inequality to the logarithm, see \cite{bishop}.
\end{proof}
\end{document}
"""

MARKDOWN = """# Linear Regression
:label:`sec_linear`

Linear regression fits a line.

## The Loss

The squared loss is

$$l(w) = \\frac{1}{2}(y - w x)^2,$$
:eqlabel:`eq_loss`

and we minimise it.

```{.python .input}
%%tab pytorch
import torch
loss = torch.nn.MSELoss()
```

## Exercises

1. Show the loss is convex.
"""

CNXML = """<document xmlns="http://cnx.rice.edu/cnxml" xmlns:m="http://www.w3.org/1998/Math/MathML">
<title>Newton's Laws</title>
<content>
<section id="a"><title>The First Law</title>
<para id="p1">A body stays at rest unless a <term>net force</term> acts on it.</para>
<equation id="e1"><m:math><m:mrow><m:mi>F</m:mi><m:mo>=</m:mo><m:mi>m</m:mi><m:mi>a</m:mi>
</m:mrow></m:math></equation>
<example id="x1"><para id="p2">A 2 kg cart accelerates.</para></example>
<exercise id="q1"><problem id="q1p"><para id="p3">Find the force.</para></problem>
<solution id="q1s"><para id="p4">It is 4 N.</para></solution></exercise>
</section></content></document>
"""


def _types(blocks):
    return [b.kind for b in blocks]


def test_tex_keeps_structure_and_title():
    parsed = parsers.parse_tex(TEX)
    assert parsed.title == "Variational Bounds" and parsed.authors == "A. Author"
    assert "definition" in _types(parsed.blocks) and "theorem" in _types(parsed.blocks)
    assert "proof" in _types(parsed.blocks)


def test_tex_equations_survive_as_latex():
    parsed = parsers.parse_tex(TEX)
    joined = " ".join(b.text for b in parsed.blocks)
    assert r"\mathbb{E}_{q}[\log p(x,z) - \log q(z)]" in joined
    assert r"$\log p(x) \geq \mathcal{L}$" in joined


def test_tex_comments_and_labels_are_gone_and_the_section_path_is_kept():
    parsed = parsers.parse_tex(TEX)
    joined = " ".join(b.text for b in parsed.blocks)
    assert "a comment that must vanish" not in joined and "def:elbo" not in joined
    theorem = next(b for b in parsed.blocks if b.kind == "theorem")
    assert theorem.where == ("Results",)


def test_a_custom_environment_is_typed_from_newtheorem():
    parsed = parsers.parse_tex(TEX)
    assert next(b for b in parsed.blocks if b.kind == "definition").term == "ELBO"


def test_a_proof_is_linked_to_its_theorem():
    chunks = chunk_blocks(parsers.parse_tex(TEX).blocks, "Book")
    proof = next(c for c in chunks if c["type"] == "proof")
    assert chunks[proof["pair_index"]]["type"] == "theorem"


def test_markdown_keeps_math_and_drops_labels():
    parsed = parsers.parse_markdown(MARKDOWN)
    joined = " ".join(b.text for b in parsed.blocks)
    assert parsed.title == "Linear Regression"
    assert r"\frac{1}{2}(y - w x)^2" in joined and ":label:" not in joined


def test_markdown_code_is_its_own_block_and_exercises_are_typed():
    parsed = parsers.parse_markdown(MARKDOWN)
    assert any(b.kind == "code" and "MSELoss" in b.text for b in parsed.blocks)
    assert any(b.kind == "exercise" for b in parsed.blocks)


def test_cnxml_types_and_pairs_exercises():
    parsed = parsers.parse_cnxml(CNXML)
    kinds = _types(parsed.blocks)
    assert parsed.title == "Newton's Laws"
    assert {"example", "exercise", "solution"} <= set(kinds)
    chunks = chunk_blocks(parsed.blocks, "Physics")
    solution = next(c for c in chunks if c["type"] == "solution")
    assert chunks[solution["pair_index"]]["type"] == "exercise"


def test_cnxml_math_is_kept_and_terms_are_found():
    parsed = parsers.parse_cnxml(CNXML)
    assert any("F = m a" in b.text for b in parsed.blocks)
    assert "net force" in [t for b in parsed.blocks for t in b.terms]


def test_a_long_section_never_splits_an_equation():
    long_text = " ".join(["word"] * 900)
    equation = r"\begin{equation}" + " ".join(["x"] * 40) + r"\end{equation}"
    tex = rf"\section{{Long}}{long_text}" + "\n\n" + equation + "\n\n" + long_text
    chunks = chunk_blocks(parsers.parse_tex(tex).blocks, "B", target_tokens=200)
    holding = [c for c in chunks if r"\begin{equation}" in c["text"]]
    assert len(holding) == 1 and r"\end{equation}" in holding[0]["text"]


def test_a_chunk_says_where_it_is():
    chunks = chunk_blocks(parsers.parse_tex(TEX).blocks, "Book")
    assert chunks[0]["header"].startswith("Book > ")


def test_layout_commands_leave_no_trace():
    tex = r"\section{Intro}\begingroup\small The prior is a distribution.\endgroup"
    joined = " ".join(b.text for b in parsers.parse_tex(tex).blocks)
    assert "The prior is a distribution." in joined
    assert "begingroup" not in joined and r"\small" not in joined


def test_a_passage_is_typed_by_its_opening_words_or_a_defining_verb():
    blocks = [
        parsers.Block("prose", "Theorem 3.1. Every bounded sequence has a limit point.", ("A",)),
        parsers.Block("prose", "Proof. Take a nested family of intervals.", ("B",)),
        parsers.Block("prose", "An eigenvector is defined as a vector kept on its line.", ("C",)),
        parsers.Block("prose", "The results were broadly similar across the runs.", ("D",)),
    ]
    assert [c["type"] for c in chunk_blocks(blocks, "Book")] == [
        "theorem", "proof", "definition", "prose",
    ]  # fmt: skip


def test_math_tokens_normalise_latex():
    assert math_tokens(r"\frac{a}{b} + \alpha_i") == ["frac", "a", "b", "alpha", "i"]

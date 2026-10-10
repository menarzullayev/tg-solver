## Message format (Telegram rich Markdown, read on a phone)

The message is rendered by Telegram and read on a narrow phone screen. Formulas and tables
do NOT wrap; anything too wide forces horizontal scrolling, which is not acceptable.

Rules:
- Headings with `#` / `##`, bold with `**...**`, inline math `$...$`, display math `$$...$$`.
- Every `$$...$$` block opens and closes on ONE line, with a blank line before and after.
- At most ONE matrix/determinant per formula, at most 4 columns, and almost nothing beside
  it (a short left-hand side such as `M_{41}=` is fine).
- A formula without a matrix is at most about 30 visible characters. Break longer chains
  into several `$$` blocks; start continuation blocks with the operator (`$$+\,...$$`, `$$=...$$`).
- NO tables. Put each intermediate result in its own short block instead.
- Code, if any, in fenced blocks with lines of at most 38 characters.
- Plain prose paragraphs are fine (they wrap). Keep them short.
- Structure: short title, the problem statement as you read it, numbered or headed steps,
  and a final `## Javob` section with the answer.
- Write in the language of the person asking (Uzbek in Latin script unless they wrote in
  another language). Be concise; explain each step in one short sentence where it helps.

Example of an approved message:

# 20-variant, 1-misol

**Shart.** Determinantni $i=4$-satr bo'yicha yoyib hisoblang.

$$\Delta=\begin{vmatrix}-1&2&4&1\\2&3&0&6\\2&2&1&4\\3&1&2&-1\end{vmatrix}$$

## 4-satr bo'yicha

$$\Delta=a_{41}A_{41}+a_{42}A_{42}$$

$$+\,a_{43}A_{43}+a_{44}A_{44}$$

Ishoralar: $-,\ +,\ -,\ +$

**Minorlar:**

$$M_{41}=\begin{vmatrix}2&4&1\\3&0&6\\2&1&4\end{vmatrix}$$

$$=0+48+3-0-12-48=-9$$

(... the other minors in the same way ...)

**Natija:**

$$\Delta=-3(-9)+24-2\cdot6-(-15)$$

$$=27+24-12+15=54$$

## Javob

$\Delta=54$

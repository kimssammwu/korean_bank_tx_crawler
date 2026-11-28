# Synthetic parser fixtures

Every HTML file in this directory was hand-written for offline tests. **None is
an IBK account response, a captured page, or evidence of successful live access.**
Account numbers, memos and amounts are deliberately fabricated test values.

The prototype parser supports one simple table with a transaction date/date-time,
deposit and withdrawal columns (or an amount plus an explicit 입금/출금 column),
and a balance column. It also supports a real table nested inside legacy canvas
markup. Result metadata comes from visible label/value table cells or dt/dd pairs;
form input values are not identity evidence. Grouped headers and script-generated
grid data are not supported until an authorised live result can be inspected.

The tests establish the behaviour of this parser, not compatibility with the
current bank website. A real integration must still verify account identity,
the query period, pagination/completeness, and values against the bank's UI.

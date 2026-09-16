

I'll start by reading the two source files and loading the deck-building skill.

<tool_call>
<function=list_files>
<parameter=path>
.
</parameter>
</function>
</tool_call>
<tool_call>
<function=read_file>
<parameter=path>
quarterly.csv
</parameter>
</function>
</tool_call>

Data read. Now I'll write the deck-building script in two parts (helpers first, then the six slides).

<tool_call>
<function=write_file>
<parameter=path>
make_deck.py
</parameter>
<parameter=content>
import csv
from pptx import Presentation
from pptx.chart.data import CategoryChartData, ChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import
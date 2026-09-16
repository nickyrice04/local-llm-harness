I'll start by loading the xlsx skill and inspecting the dirty CSV.

<tool_call>
<function=use_skill>
<parameter=name>
xlsx-openpyxl
</parameter>
</function>
</tool_call>
<tool_call>
<function=list_files>
<parameter=path>
.
</parameter>
</function>
</tool_call>
I'll start by checking the workspace to see what's there, then write the script and tests.

<tool_call>
<function=run_command>
<parameter=command>
ls -la && python3 --version
</parameter>
</function>
</tool_call>
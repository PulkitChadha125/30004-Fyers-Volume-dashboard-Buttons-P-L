#!/usr/bin/env python3

# Test syntax of Server2.py
try:
    import ast
    with open('Server2.py', 'r') as f:
        content = f.read()
    
    # Parse the AST
    ast.parse(content)
    print("✅ Server2.py syntax is valid!")
    
except SyntaxError as e:
    print(f"❌ Syntax error in Server2.py:")
    print(f"Line {e.lineno}: {e.text}")
    print(f"Error: {e.msg}")
    
except Exception as e:
    print(f"❌ Error reading Server2.py: {e}")

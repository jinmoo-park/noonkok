# Replace analyze endpoint in main.py

with open('main.py', 'r', encoding='utf-8') as f:
    content = f.read()

with open('new_analyze_750px.py', 'r', encoding='utf-8') as f:
    new_endpoint = f.read()

# Find start of analyze function
start_marker = '@app.post("/analyze")'
start_idx = content.find(start_marker)

if start_idx == -1:
    print("ERROR: Could not find analyze endpoint")
    exit(1)

# Find end of function (look for next line that starts with @ or end of file)
lines = content[start_idx:].split('\n')
end_line_idx = 0

for i, line in enumerate(lines[1:], 1):  # Skip first line (@app.post)
    if line.strip().startswith('@') or line.strip().startswith('if __name__'):
        end_line_idx = i
        break

if end_line_idx == 0:
    # No next function found, go to end
    end_idx = len(content)
else:
    # Calculate actual position
    end_idx = start_idx + sum(len(l) + 1 for l in lines[:end_line_idx])

print(f"Replacing from position {start_idx} to {end_idx}")
print(f"Old endpoint: {end_idx - start_idx} characters")
print(f"New endpoint: {len(new_endpoint)} characters")

# Replace
new_content = content[:start_idx] + new_endpoint.strip() + '\n\n' + content[end_idx:]

# Write back
with open('main.py', 'w', encoding='utf-8') as f:
    f.write(new_content)

print("✅ Successfully replaced analyze endpoint!")
print(f"New file size: {len(new_content)} characters")

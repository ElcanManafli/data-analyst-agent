
from agent import sanitize_error_for_llm
msg = sanitize_error_for_llm(ValueError("could not convert string to float: 'SecretClient_450'"))
print(msg)
assert msg == "ValueError: could not convert string to float: '<REDACTED>'" or ("ValueError" in msg and "<REDACTED>" in msg and "SecretClient_450" not in msg)
print('OK')

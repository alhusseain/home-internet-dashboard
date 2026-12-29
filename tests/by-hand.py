"""Runs a command on a terminal and presses Enter at every question, like someone who accepts each suggestion."""
import os, pty, re, select, sys, time
pid, end = pty.fork()
if pid == 0: os.execvp(sys.argv[1], sys.argv[1:])
seen, answered, stop = b"", 0, time.time() + 90
while time.time() < stop:
    if select.select([end], [], [], 1)[0]:
        try: new = os.read(end, 4096)
        except OSError: break                       # it has finished
        if not new: break
        seen += new
    if re.search(rb"\]: $", seen[answered:]) or re.search(rb"there is none: $", seen[answered:]): answered = len(seen); os.write(end, b"\n")
print(seen.decode(errors="replace").replace("\r", "")); sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))

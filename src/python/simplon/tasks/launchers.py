"""The launcher's drift check (si#690): `support launchers`, the same shape as `support completion`.

Measured by cleon-firn's session (2026-11-14): `cleon-firn.sh` / `.cmd` are rendered from
`simplon/templates/launch.{sh,cmd}.j2` with no product edits, and nothing checked that they still match
the template - `support completion` and `support github workflows` have a `--check`, the launcher had
none, and netctl carried its own guard test for the same question. The launchers are committed, so the
template and the file can disagree, and one command has to serve the pre-commit hook and the CI step.

THE ONE RENDERER OF THE LAUNCHERS LIVES HERE (moved down from `cli.bootstrap`, si#690, the si#392
precedent): a command may not import the cli layer, and `simplon init` - scaffold and `--launchers-only` -
imports it from here. What `--check` compares is `launcher_bytes`, the bytes `write_launchers` writes,
read off the same inputs: the block dir off the existing shell launcher's `LAUNCH_ORCH_DIR` line, the
names the manifest passes through, the python root's shape. A refusal names the command that was typed
(`who`), so one reached through `support launchers` does not speak for `simplon init`.

A KERNEL MECHANISM: the root and the product name arrive through `simplon.manifest.context.current()`.
"""
from __future__ import annotations

import difflib
import posixpath
import re
from collections.abc import Callable
from importlib.resources import files
from pathlib import Path

import yaml

from simplon.adapters import nexusclient, oras, pyvenv
from simplon.kernel import log, secrets
from simplon.manifest import context, launcherenv, layout, yamlkeys
from simplon.manifest.layout import validate_relative_dir
from simplon.model import layouttemplate
from simplon.tasks import pythonlock

#: Who a refusal below speaks for when the caller does not say: the route that existed first (si#407).
INIT_ROUTE = "simplon init --launchers-only"


# A product name is a lowercase slug: it becomes the shim/manifest filename, the manifest `product:` label,
# the LAUNCH_PRODUCT diagnostic token and the `<PRODUCT>_ENV` variable stem. The package itself is the FIXED
# identifier `orchestrator` (as in netctl), so a hyphenated slug never has to be a Python identifier.
_PRODUCT_RE = re.compile(r"^[a-z][a-z0-9-]*$")

# A product that has a package of its own calls it `orchestrator` (`entry_module`). The BLOCK DIR
# above it is LAUNCH_ORCH_DIR: it holds `.venv`, `requirements.txt` and the package (`<block>/orchestrator`
# under the template, `<block>/src/python/orchestrator` before it, si#936), and it is the part
# that MOVES (#4). The package NAME does not move with it: it is an identifier resolved on PYTHONPATH,
# which the shim points at `$LAUNCH_ORCH_DIR` (templated) or `$LAUNCH_ORCH_DIR/src/python` wherever that is. `paths.py` finds the repo root
# by walking up to the manifest marker (netctl#737), so a deeper block dir needs no hand-edit either.
#
# THE DEFAULT IS WHERE THE BLOCK ACTUALLY GOES (si#130), and it did not used to be. `orchestrator/` at the
# target root was the layout this scaffolder grew up in and nobody else's practice: netctl passes
# `deploy/provision/orchestrator`, biz-cockpit passes it, and si#24 moved the kernel's own block under
# `deploy/` too, because each of their structure rules reserves the repository root. So the old default
# was a shape every consumer corrected on the command line, and the page that documented it taught the
# layout twice - once as shown, once as corrected four lines below.
#
# It is still a PARAMETER and not a decree, and the alternative simply changed sides: a product that owns
# its repository root now passes `--orch-dir orchestrator`, which is the mirror image of what every
# product passed before. Nothing existing moves - every current consumer already states the value it
# wants, and this changes what a NEW scaffold does.
DEFAULT_ORCH_DIR = "deploy/provision/orchestrator"   # the PRE-template default (si#130); see TEMPLATE_ORCH_DIR

# si#936: where a FRESH `init` puts the block when it declares the directory template (`src/<technology>/
# <project>`: the orchestrator is a python project). This is the default for a fresh init. `DEFAULT_ORCH_DIR`
# stays what it was, the shape existing products keep, and `--launchers-only` reads the block off the
# launcher (and the shape off the manifest's `layout.template`) rather than defaulting at all.
TEMPLATE_ORCH_DIR = layouttemplate.PLACES["orchestrator"]

def python_root(templated: bool) -> str:
    """Where, below the block dir, the python import root sits: the block dir itself under the template
    (it IS the python project dir, si#936 R9), `/src/python` for a product that predates it."""
    return "" if templated else "/src/python"


#: What the launcher runs for a product with no entry package (si#671), and for one that has its own.
KERNEL_ENTRY = "simplon.cli.product"
PACKAGE_ENTRY = "orchestrator"


def entry_package(block: Path) -> Path | None:
    """The product's own entry package under the block dir, or None when it has none (si#671).

    ITS `__main__.py` DECIDES, not the directory: `python -m orchestrator` needs exactly that file. A
    directory alone is what git leaves behind (`__pycache__/`) when the package is deleted, and also where a
    product with no entry point of its own keeps the modules its `impl:`s name."""
    for root in ("src/python", ""):
        package = block / root / PACKAGE_ENTRY
        if (package / "__main__.py").is_file():
            return package
    return None


def entry_module(target: Path, orch_dir: str) -> str:
    """The module the launchers of the product at `target` run. DECIDED AT RENDER TIME and written into the
    launcher, so at run time a package that is missing or fails to import stays a failure: a launcher that
    looked for itself could not tell a deleted package from a broken checkout."""
    return PACKAGE_ENTRY if entry_package(target / orch_dir) else KERNEL_ENTRY


def pkg_dir_for(orch_dir: str, templated: bool = True) -> str:
    """The directory of the product's own package, relative to the scaffold target, for a given block dir. A fresh
    scaffold is templated, so that is the default; `templated=False` is the pre-template shape."""
    return f"{orch_dir}{python_root(templated)}/orchestrator"


def validate_orch_dir(value: str) -> str:
    """Return the normalised block directory if it is a plain relative path, else raise ValueError. The
    rule and its reasoning live in `validate_relative_dir`; this names the value and the good example."""
    return validate_relative_dir(
        value, "orchestrator directory",
        f"give a plain relative path under the scaffold target, e.g. {TEMPLATE_ORCH_DIR!r} (the default for a fresh init; {DEFAULT_ORCH_DIR!r} is "
        f"the pre-template shape) or 'orchestrator' for a product that owns its repository root; the Windows shim gets its "
        f"backslashes written for it",
        inside="the target directory")


def validate_product_name(name: str) -> str:
    """Return the trimmed product name if it is a legal lowercase slug, else raise ValueError. Enforced up
    front so a bad name fails loudly here, not as a broken filename / manifest label downstream."""
    trimmed = (name or "").strip()
    if not _PRODUCT_RE.match(trimmed):
        raise ValueError(
            f"product name {name!r} is invalid; use a lowercase slug matching {_PRODUCT_RE.pattern} "
            f"(a letter, then letters/digits/hyphens), e.g. 'fooctl'")
    return trimmed


def env_var_name(name: str) -> str:
    """The active-environment variable stem for a product: `netctl` -> `NETCTL_ENV`, `foo-ctl` -> `FOO_CTL_ENV`."""
    return name.upper().replace("-", "_") + "_ENV"


#: The container route's check that the kernel which runs is the image's own (si#366), as one line of
#: Python both launchers paste after `pip install --user`. A `simplon==` pin in requirements.txt other
#: than the image's own was installed into the user base, which comes first on sys.path, and every command
#: then ran that kernel and said nothing.
#:
#: RUN AS `python -I`, AND THAT IS THE POINT. Isolated mode keeps the user site off sys.path, so the
#: simplon this compares against is the image's - and the code doing the comparing is the image's
#: interpreter with no kernel import at all. A check inside the kernel would run in the shadow itself, and
#: the shadow that matters is the OLD one (a requirements.txt left behind by an image bump), which would
#: not carry it. `-I` also ignores PYTHONUSERBASE, so the user base is handed over as an argument.
#:
#: AN EDITABLE INSTALL IS NOT A SHADOW: `-e .` is how simplon's own requirements.txt runs the working tree
#: being developed, on purpose. Only an index install of another version is refused.
#:
#: ONE LINE, AND NO CHARACTER EITHER SHELL TOUCHES inside double quotes - no `$`, backtick, `"`, `\\`, `!`
#: for bash; no `%`, `^`, `&`, `|`, `<`, `>` for cmd.exe. `test_the_check_survives_both_launchers_quoting`
#: holds that, and the argv is: user base, requirements file, pin file, product - the last three only for
#: the sentence.
USERBASE_CHECK = (
    "import sys,sysconfig; from importlib import metadata as m; ub,req,pin,prod=sys.argv[1:5]; "
    "site=sysconfig.get_path('purelib','posix_user',{'userbase':ub}); "
    "found=[d for d in m.distributions(path=[site]) if (d.metadata['Name'] or '').lower()=='simplon']; "
    "own=m.version('simplon'); "
    "bad=[d.version for d in found if not d.version==own and not 'editable' in (d.read_text('direct_url.json') or '')]; "
    "bad and print(prod+': '+req+' pins simplon '+bad[0]+', and pip installed it over the simplon '+own+' the kernel "
    "image carries ('+pin+'), so every command would run '+bad[0]+' - make the simplon pin there and the image "
    "in that file agree, and run again.',file=sys.stderr); "
    "sys.exit(2 if bad else 0)"
)


#: IS THIS VENV WHOLE, ASKED THE ONLY WAY A WINDOWS VENV CAN BE ASKED (si#847, the `.cmd` half of si#844).
#: The `.sh` reads the interpreter out of pip's shebang. On Windows there is none to read: it is embedded in
#: `pip.exe`, and `Scripts\\python.exe` is a redirector that finds its base python through `pyvenv.cfg`. A
#: venv whose base Python was uninstalled or moved keeps both files, so `if not exist "%VPIP%"` passed it.
#: So the launcher's host python STARTS the venv's python, with a time limit, and asks it to import pip and
#: name its prefix. Presence is not capability; this is the smallest real instance.
#:
#: Three values, one meaning each: 0 whole (silent), 3 broken (one line naming the venv and why; the
#: launcher rebuilds), 2 no verdict (it did not answer in time; a slow venv is not thrown away on a guess).
#: Any other value is the probe itself failing, and the launcher treats it as no verdict too. The prefix is
#: compared with `samefile`, the rule `simplon.adapters.pyvenv._pip_is_this_venvs` applies, so a venv
#: reached through a link is not rebuilt every run.
#:
#: Same constraints as USERBASE_CHECK: one line, nothing cmd.exe touches inside double quotes. argv: venv,
#: its python, product (for the sentence), seconds. `test_launch_cmd_venv_check` runs it against real venvs.
VENV_CHECK = (
    "import os,subprocess,sys,threading; venv,py,prod,secs=sys.argv[1:5]; "
    "say=lambda what,rc: sys.exit(print(prod+': the venv at '+venv+' '+what,file=sys.stderr) or rc); "
    "os.path.isfile(py) or say('has no python at '+py,3); "
    "p=subprocess.Popen([py,'-c','import sys,pip; print(sys.prefix)'],stdin=subprocess.DEVNULL,"
    "stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True); "
    "t=threading.Timer(float(secs),p.kill); t.start(); out,err=p.communicate(); late=not t.is_alive(); "
    "t.cancel(); "
    "late and say('did not answer within '+secs+' s when its python was started; it is left as it is',2); "
    "p.returncode and say('has a python that does not run with pip ('+([l.strip() for l in err.splitlines() "
    "if l.strip()] or ['exit code '+str(p.returncode)])[-1]+')',3); "
    "here=out.strip(); "
    "os.path.isdir(here) and os.path.samefile(here,venv) or say('has a python that runs as '+(here or 'nothing')"
    "+', not as this venv',3)"
)


#: THE PINNED pip FOR A HOST WITHOUT ensurepip, from the address and with the sha256 `simplon.adapters.pyvenv` names
#: (si#1399, si#1459). It writes the file only when the sum agrees and says why otherwise. Same constraints as USERBASE_CHECK; `T`
#: runs the download so that its exception is a value, since one line has no `except`. argv: product, where to write.
GET_PIP = (
    "import hashlib,pathlib,sys,urllib.request as r; from concurrent.futures import ThreadPoolExecutor as T; "
    f"prod,to=sys.argv[1:3]; url='{pyvenv.PIP_URL}'; want='{pyvenv.PIP_SHA256}'; "
    "got=T(1).submit(lambda: r.urlopen(url,timeout=60).read()); bad=got.exception(); "
    "bad and sys.exit(prod+': could not load '+url+': '+str(bad)); "
    "have=hashlib.sha256(got.result()).hexdigest(); "
    "have==want or sys.exit(prod+': '+url+' has the sha256 '+have+' and not '+want+'; it was not run'); "
    "pathlib.Path(to).write_bytes(got.result())"
)


#: What `PIP_INDEX` ends with when DELIVERY_NEXUS_URL is no address, so that the launcher does not take it for pip's failure
#: and advise something about pip.
BAD_ADDRESS = 78

#: PIP THROUGH THE NETWORK'S PACKAGE SERVER (si#1053), `simplon.adapters.nexusclient` for the moment before there is a
#: kernel to import: with DELIVERY_NEXUS_URL set and no PIP_INDEX_URL it loads one file as pip would, and starts the
#: command given to it with that index. Any other answer is one sentence and the command as it is. A file and not a list,
#: because a server whose licence nobody accepted gives lists and no file. THE FILE MAY BE AN OLD COPY of a server that takes
#: in nothing new, so a command that fails with that index runs once more without it - but not one that installs by checksum
#: and got other bytes (si#1403): that is the server's answer, and a second try would hide it. OVER HTTPS ONLY, since pip
#: may install without hashes here, and no host is ever named to pip as trusted. An address with a login, or that is none, stops the run
#: and is not shown; any other is built again from its parts. A DAEMON THREAD ASKS, and what it says or dies of lands in
#: `said`: the timeout of a socket counts from byte to byte, and a server that drips would hold the launcher for minutes.
#: Same constraints as USERBASE_CHECK. argv: product, the command.
PIP_INDEX = (
    "import os,subprocess,sys,threading as t,urllib.request as r; from urllib.parse import urlsplit as u; "
    "prod,cmd,env,said=sys.argv[1],sys.argv[2:],dict(os.environ),[]; tell=lambda s: print(prod+': '+s,file=sys.stderr); "
    f"raw=env.get('{nexusclient.VARIABLE}','').strip(); t.excepthook=lambda a: said.append(a.exc_value); "
    "within=lambda f,s: (lambda w: (said.clear(),w.start(),w.join(s),(said or [None])[0])[3])"
    "(t.Thread(target=lambda: said.append(f()),daemon=True)); "
    "at=within(lambda: (lambda s: (s.scheme,s.hostname or '',s.port,s.path.rstrip('/')))(u(raw)),9) if raw else None; "
    "known='@' not in raw and isinstance(at,tuple) and at[0] in ('http','https') and at[1]; "
    f"raw and not known and (tell('{nexusclient.NO_ADDRESS}'),sys.exit({BAD_ADDRESS})); "
    "scheme,host,port,path=at or ('','',None,''); "
    "base=scheme+'://'+('['+host+']' if ':' in host else host)+(':'+str(port) if port else '')+path; "
    "repo=base+'/repository/pypi/'; tls=scheme=='https'; want=bool(raw) and not env.get('PIP_INDEX_URL'); "
    "keep=lambda s,q,a: a if a.status//100 in (4,5) else r.HTTPErrorProcessor.https_response(s,q,a); "
    "web=r.build_opener(type('Q',(r.HTTPErrorProcessor,),{'https_response':keep})); "
    f"ask=lambda: [(a.status,a.read(2000)) for p in ('{nexusclient.LISTS['pypi']}','{nexusclient.PROBES['pypi']}') "
    f"for a in [web.open(repo+p,timeout={nexusclient.TIMEOUT_S:g})]][1]; "
    f"got=within(ask,{2 * nexusclient.TIMEOUT_S:g}) if want and tls else None; "
    "code,body=got if isinstance(got,tuple) else (None,b''); root=getattr(got,'reason',None) or got; "
    f"why='pip {nexusclient.PLAIN_HTTP}' if not tls else 'nobody has accepted its licence' if "
    f"'{nexusclient.LICENCE_TEXT}' in body.decode(errors='replace').lower() else 'HTTP '+str(code) if code else "
    f"'no answer within {2 * nexusclient.TIMEOUT_S:g} s' if got is None else "
    "str(root) if isinstance(root,OSError) else type(got).__name__; good=want and tls and code==200; "
    "want and not good and tell(base+' gives no Python package ('+why+'), so pip loads from the internet'); "
    "ours=dict(env,PIP_INDEX_URL=repo+'simple'); ours.get('SSL_CERT_FILE') and ours.setdefault('PIP_CERT',ours['SSL_CERT_FILE']); "
    "heard=[]; hear=lambda p: ([(sys.stderr.write(l),heard.append(l)) for l in p.stderr],p.wait())[1]; "
    "good and (hear(subprocess.Popen(cmd,env=ours,stderr=subprocess.PIPE,text=True,errors='replace'))==0 and sys.exit(0),"
    "'--require-hashes' in cmd and 'DO NOT MATCH THE HASHES' in ''.join(heard) and (tell(base+' gives other bytes than the "
    "checkout names, so pip does not run again. See what that server holds; with "
    f"{nexusclient.VARIABLE}= in front the packages come from the internet'),sys.exit(1)), "
    "tell('pip failed with the packages of '+base+' (its own words are above). It runs once more, from the internet')); "
    "os.name=='nt' and sys.exit(subprocess.call(cmd,env=env)); os.execvpe(cmd[0],cmd,env)"
)


#: WHETHER AN INSTALL IS DUE, for cmd.exe, which cannot compare file times: `_install_due` of the shell launcher, which has the
#: reasons. 0 is no. argv: the directory with the stamps, requirements.txt, the lock.
DEPS_DUE = (
    "import os,sys; j=os.path.join; t=os.path.getmtime; d,r,k=sys.argv[1:4]; "
    "v,h=j(d,'.deps-stamp'),j(d,'.deps-hashed'); l=os.path.isfile(k); "
    "s=h if l else v; sys.exit(0 if os.path.isfile(s) and t(s)>=t(r) and not (l and (os.path.isfile(v) or t(k)>t(s))) else 1)"
)

#: What `LOCKED` ends with when every package was installed by checksum; 0 is an install by version.
HASHED = 10

#: The copy of the lock an install goes by, in the place it fills. Renamed to `.deps-hashed` when the install is good, so the
#: stamp names what was installed, also when the lock became another one meanwhile; and it is as old as the start of the install,
#: so such a lock is newer.
INSTALLING = ".installing.lock"

#: What the .cmd writes the stamp with, which the .sh does itself: the copy renamed, or an empty stamp for an install by version.
STAMP = (
    "import os,pathlib,sys; d=pathlib.Path(sys.argv[1]); h=d/os.environ['LAUNCH_HOW']; "
    f"h.touch() if h.name=='.deps-stamp' else (d/'{INSTALLING}').replace(h)"
)

#: The oldest Python a lock is for, which is the oldest simplon runs under.
OLDEST = tuple(int(part) for part in pythonlock.PYTHONS[0].split("."))

#: THE PRODUCT'S PACKAGES, BY CHECKSUM WHEN THE CHECKOUT NAMES THEM (si#1403), on both routes and before there is a kernel.
#: No lock: one sentence and pip as before, and only here, where something is installed, so not in every command. A lock whose
#: `# read` lines (`pythonlock.digest`) are not the files of this checkout installs nothing. `support launchers` alone gets
#: past that, by version, because it is what writes the lock and needs a kernel to run. pip asks for no checksum of a package
#: that is there already, and takes none away, so A LAUNCHER WITH A LOCK INSTALLS INTO AN EMPTY PLACE. Each kind of install has
#: a stamp of its own, both go before pip starts, and one by version, by an older launcher too, makes the next one due. The
#: second pip puts in what has no checksum, a tree of the checkout; `--no-index` holds it to that, so a package the lock
#: forgot is red. Same constraints as USERBASE_CHECK. argv: `PIP_INDEX`, product, requirements.txt, the lock, '1' for `support
#: launchers`, the place the packages go to, and pip's own command as far as its options. WITHOUT A COMMAND IT IS ASKED BEFORE
#: THE PLACE IS EMPTIED: HASHED when the lock fits and is, byte for byte, the one in the place's `.deps-hashed`, so the place
#: is kept. The lock knows a tree of the checkout by its project files alone and not by its code, so with a tree the stamp stays
#: old, and the call with pip that follows runs the second pip only; without one the stamp has its new time and nothing follows; 0 when the place has to be made new; 1, with the reason, for a lock that does not fit or a Python too old.
LOCKED = (
    "import hashlib,os,signal,subprocess,sys; from pathlib import Path as P; signal.signal(2,signal.SIG_DFL); "
    "through,prod,req,lock,writes,place=sys.argv[1:7]; cmd=sys.argv[7:]; again='./'+prod+'.sh support launchers'; "
    "tell=lambda s: print(prod+': '+s,file=sys.stderr); there=os.path.isfile(lock); raw=P(lock).read_bytes() if there else b''; "
    "heard=[]; hear=lambda p: ([(sys.stderr.write(l),heard.append(l)) for l in p.stderr],p.wait())[1]; "
    "pip=lambda *a: hear(subprocess.Popen([sys.executable,'-I','-c',through,prod,*cmd,*a],stderr=subprocess.PIPE,"
    "text=True,errors='replace')); "
    "at=lambda p: os.path.normpath(os.path.join(os.path.dirname(lock),p)); "
    "own=lambda p: hashlib.sha256(chr(10).join(s for s in (l.strip() for l in P(p).read_text('utf-8','replace')"
    ".splitlines()) if s and s[0] not in '#').encode()).hexdigest() if os.path.isfile(p) else ''; "
    "read=[l.split(None,3)[2:] for l in raw.decode('utf-8','replace').splitlines() if l.startswith('# read ')]; "
    "off=[at(p) for s,p in read if not own(at(p))==s] if read else [req]; "
    "there and off and not writes and (tell(lock+' was not written for '+off[0]+' as it is now, so nothing is installed. Run '"
    "+again+', which writes it again, look at what changed, and commit both'),sys.exit(1)); "
    "mark=lambda n: os.path.join(place,n); "
    "stamps=[n for n in map(mark,('.deps-stamp','.deps-hashed')) if os.path.isfile(n)]; "
    "keep=there and not off and stamps==[mark('.deps-hashed')] and P(stamps[0]).read_bytes()==raw; "
    "trees=[p for s,p in read if os.path.basename(p) in ('pyproject.toml','setup.py')]; "
    f"keep and not cmd and (trees or os.utime(stamps[0]),sys.exit({HASHED})); "
    f"cmd or min(sys.version_info[:2],{OLDEST})=={OLDEST} or (tell(sys.executable+' is '"
    "+'.'.join(str(n) for n in sys.version_info[:2])+', and simplon needs Python "
    f"{'.'.join(map(str, OLDEST))} or newer, so no new environment is made and nothing was removed. Put a newer one first on "
    "PATH'),sys.exit(1)); "
    "cmd or sys.exit(0); keep or [os.remove(n) for n in stamps]; "
    "there or tell('there is no '+lock+', so pip installs by version and not by checksum. '+again+' writes it; commit it'); "
    "there and off and tell(lock+' was not written for '+off[0]+' as it is now, so this one command runs with packages "
    "installed by version, and writes it again'); "
    "there and not off or sys.exit(pip('-r',req)); "
    f"P(mark('{INSTALLING}')).write_bytes(raw); code=0 if keep else pip('--require-hashes','-r',mark('{INSTALLING}')); "
    f"code and not code=={BAD_ADDRESS} and tell('nothing was installed: a package named above has other bytes than '+lock+' "
    "says. Do not write that file again to get past it: find out first where those bytes come from' if "
    "'DO NOT MATCH THE HASHES' in ''.join(heard) else 'pip did not install what '+lock+' names, for the reason above. The head "
    "of that file says which platforms and versions of Python it is for'); "
    "code and sys.exit(code); "
    "code=0 if keep and not trees else subprocess.call([*cmd,'--no-index','--no-deps','--no-build-isolation','-r',req]); "
    "code and tell('a package of the checkout was not installed, for the reason above' if keep else lock+' does not hold everything '+req+' asks for. Run '+again+', which writes it again'); "
    f"sys.exit(code or {HASHED})"
)


#: What a refusal both shells print verbatim may not hold: quotes and the metacharacters of bash (inside
#: single quotes) and cmd.exe (an `echo`). Parentheses are escaped for cmd.exe, inside whose `if (...)` block
#: a bare `)` would end the block.
_UNSAFE_IN_A_SHELL_LINE = set("'\"%!^&|<>`$")


def retired_check(shell: str, product: str) -> str:
    """The launcher lines that refuse a retired variable before a route is picked (si#1224 review), from the one
    table `estates.RETIRED`. `shell` is `sh` or `cmd`; `product` is the name the batch launcher prints."""
    from simplon.adapters import estates

    lines: list[str] = []
    for retired, instead in estates.RETIRED.items():
        said = f"{retired} is retired (si#1224): {instead}"
        unsafe = sorted(_UNSAFE_IN_A_SHELL_LINE & set(said))
        if unsafe:
            raise ValueError(f"the refusal of {retired} holds {''.join(unsafe)}, which a launcher cannot print as it is")
        if shell == "sh":
            lines += [f'if [ -n "${{{retired}:-}}" ]; then',
                      f"    printf '%s: %s\\n' \"$LAUNCH_PRODUCT\" '{said}' >&2",
                      "    exit 1",
                      "fi"]
        else:
            lines += [f"if defined {retired} (",
                      f"    >&2 echo {product}: {said.replace('(', '^(').replace(')', '^)')}",
                      "    exit /b 1",
                      ")"]
    return "\n".join(lines)


#: The parts of the "no orchestrator here" check only a launcher that runs the product's own package has
#: (si#671). The message's last lines are the way out for a product that deleted the package on purpose.
_PACKAGE_NEEDED_CMD = (
    'if not defined ORCH_MISSING if not exist "%LAUNCH_ORCH_DIR%{{ python_root_win }}\\%LAUNCH_MODULE%\\" '
    'set "ORCH_MISSING=%LAUNCH_ORCH_DIR%{{ python_root_win }}\\%LAUNCH_MODULE%"\n')
_WITHOUT_PACKAGE_SH = """\
        printf '%s: If the package was deleted on purpose, render the launchers again; they then run %s\\n' \\
            "$LAUNCH_PRODUCT" '""" + KERNEL_ENTRY + """:' >&2
        printf '%s:   simplon init %s --dir . --launchers-only\\n' "$LAUNCH_PRODUCT" "$LAUNCH_PRODUCT" >&2
"""
_WITHOUT_PACKAGE_CMD = """\
    >&2 echo {{ product }}: If the package was deleted on purpose, render the launchers again; they then run
    >&2 echo {{ product }}: """ + KERNEL_ENTRY + """:
    >&2 echo {{ product }}:   simplon init {{ product }} --dir . --launchers-only
"""


def _render_launcher(name: str, template: str, orch_dir: str, env_pass: tuple[str, ...] = (),
                     templated: bool = True, estates_var: str = "", module: str = KERNEL_ENTRY,
                     python_roots: tuple[str, ...] = ()) -> str:
    """Read a launcher template from package data and fill in the product name + the block dir.

    Package data rather than a string constant: the launchers are read by
    humans debugging a broken checkout, and a .sh file in the tree beats a
    triple-quoted blob in a Python module.

    The block dir goes in twice under two spellings, because cmd.exe wants
    backslashes: a nested `deploy/provision/orchestrator` carried over verbatim
    is the kind of path that half-works until it meets a tool that does not
    normalise it. Only `LAUNCH_ORCH_DIR` is substituted -- the venv, the
    requirements file and PYTHONPATH DERIVE from that variable inside the
    template, which is what keeps a half-parametrised shim from being possible.

    THE BATCH LAUNCHER IS THE EXCEPTION, and si#201 widened it rather than
    introduced it. Its container route needs the block dir in POSIX form (the
    path inside a Linux container) and the product's environment-variable
    prefix, and cmd.exe strips a prefix off a variable only through delayed
    expansion -- the `endlocal & set "X=!Y!"` shape, which is the kind of batch
    a reader debugging a broken checkout should not have to hold in their head.
    So `{{ orch_dir }}` and `{{ product_env_prefix }}` are substituted there
    too, for the same reason `{{ orch_dir_win }}` already was.

    `env_pass` is the union of the commands' `env: pass:` lists (si#467, si#492), as space-separated NAMES: both
    launchers read no YAML, so the list is written into them, and each name is forwarded by name only.
    Validated by `launcherenv.declared` before it gets here, so nothing in it needs quoting.

    `{{ forwarded }}` / `{{ forwarded_sh }}` are the FIXED names both launchers forward, from the one
    constant `launcherenv.FORWARDED`, space- and `|`-separated for the batch loop and the shell `case` arm:
    two hand-kept copies drifted by `GH_TOKEN` (si#479).

    `{{ estates_var }}` is the variable `cd: estates: env_var:` names (si#883), or empty: the `.sh` container
    route mounts the operator's directory it names. Validated as a POSIX name by `estates.declared` first.

    `{{ python_root }}` is where the import root sits below the block dir (si#936): empty when `templated`
    (the block dir is the python project dir), `/src/python` otherwise, so a product that predates the
    template re-renders to the launcher it already has. `_win` is the backslash spelling, `_hint` the
    prose one the "no orchestrator here" message prints.

    `python_roots` are the product's further import roots (`layout: python_roots:`, si#1053), after the orchestrator's own
    and before the caller's PYTHONPATH, in the spelling of each route: `_sh`, `_win`, and `_src` in the container.

    `module` is what the launcher runs (`entry_module`). The package is one of the paths the launcher needs
    only when it is what it runs, so the check and its message carry it only then (si#671).
    """
    # files("simplon") and then joinpath -- not files("simplon.templates"):
    # the templates directory is not a package and has no __init__.py.
    raw = files("simplon").joinpath("templates", template).read_text(encoding="utf-8")
    own = module == PACKAGE_ENTRY
    return (raw.replace("{{ package_needed_sh }}", ' "$LAUNCH_ORCH_DIR{{ python_root }}/$LAUNCH_MODULE"' if own else "")
               .replace("{{ package_needed_cmd }}", _PACKAGE_NEEDED_CMD if own else "")
               .replace("{{ block_holds }}", " and {{ python_root_hint }}" + module if own else "")
               .replace("{{ block_holds_win }}", " and {{ python_root_hint_win }}" + module if own else "")
               .replace("{{ without_package_sh }}", _WITHOUT_PACKAGE_SH if own else "")
               .replace("{{ without_package_cmd }}", _WITHOUT_PACKAGE_CMD if own else "")
               .replace("{{ module }}", module)
               .replace("{{ userbase_check }}", USERBASE_CHECK)
               .replace("{{ venv_check }}", VENV_CHECK)
               .replace("{{ get_pip }}", GET_PIP)
               .replace("{{ pip_wheel }}", pyvenv.PIP_WHEEL)
               .replace("{{ locked }}", LOCKED)
               .replace("{{ hashed }}", str(HASHED))
               .replace("{{ installing }}", INSTALLING)
               .replace("{{ stamp }}", STAMP)
               .replace("{{ deps_due }}", DEPS_DUE)
               .replace("{{ hashed_and_one }}", str(HASHED + 1))
               .replace("{{ lock }}", pythonlock.LOCK)
               .replace("{{ pip_index }}", PIP_INDEX)
               .replace("{{ python_roots_sh }}", "".join(f":$ROOT/{root}" for root in python_roots))
               .replace("{{ python_roots_src }}", "".join(f":/src/{root}" for root in python_roots))
               .replace("{{ python_roots_win }}",
                        "".join(";%LAUNCH_ROOT%\\" + root.replace("/", "\\") for root in python_roots))
               .replace("{{ product }}", name)
               .replace("{{ product_env_prefix }}", env_var_name(name).removesuffix("_ENV"))
               .replace("{{ env_pass }}", " ".join(env_pass))
               .replace("{{ estates_var }}", estates_var)
               .replace("{{ retired_check_sh }}", retired_check("sh", name))
               .replace("{{ retired_check_cmd }}", retired_check("cmd", name))
               .replace("{{ forwarded_sh }}", "|".join(launcherenv.FORWARDED))
               .replace("{{ forwarded }}", " ".join(launcherenv.FORWARDED))
               .replace("{{ python_root_hint }}", "" if templated else "src/python/")
               .replace("{{ python_root_hint_win }}", "" if templated else "src\\python\\")
               .replace("{{ python_root_win }}", python_root(templated).replace("/", "\\"))
               .replace("{{ python_root }}", python_root(templated))
               .replace("{{ orch_dir_win }}", orch_dir.replace("/", "\\"))
               .replace("{{ orch_dir }}", orch_dir))


def render_estate(product: str) -> str:
    """`<product>.sh` of an estate's repository (si#1149): it runs the published library `estate.yaml` names. The
    pinned oras it downloads is `adapters.oras`'s, version and checksums, so the two cannot name two."""
    hosts = {"x86_64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
    rows = [f"            {system.capitalize()}-{machine}) host={system}_{arch}; sum={oras._SHA256[(system, arch)]} ;;"
            for system in ("linux", "darwin") for machine, arch in hosts.items()]
    plain = [name for name, role in launcherenv.FORWARDED_ROLES.items() if role == secrets.PLAIN]
    raw = files("simplon").joinpath("templates", "estate.sh.j2").read_text(encoding="utf-8")
    for key, value in {"product": validate_product_name(product), "oras_version": oras.ORAS_VERSION,
                       "oras_releases": oras._RELEASES, "oras_hosts": "\n".join(rows),
                       "forwarded": " ".join(plain)}.items():
        raw = raw.replace("{{ " + key + " }}", value)
    return raw


def shim_relpath(name: str) -> str:
    """The rendered shim's relative path (the one file that must be executable)."""
    return f"{validate_product_name(name)}.sh"


#: The two line endings a scaffolded file can carry, named so the choice below reads as a choice.
CRLF, LF = "\r\n", "\n"

#: The suffixes cmd.exe reads. Everything else a scaffold writes - the shell shim, the manifest, the
#: generated python - is read on the host the product RUNS on, and that host wants LF.
_BATCH_SUFFIXES = (".cmd",)


def newline_for(rel: str) -> str:
    """The line ending the scaffolded file at `rel` must carry, decided by the host that will RUN it (si#57).

    NOT the host that scaffolds it, which is what `Path.write_text` does by default: `newline=None`
    translates `\n` to `os.linesep`, so the launcher a Linux CI job writes reaches a Windows user as LF and
    the launcher a Windows developer writes reaches a Linux user as CRLF. A generator whose output depends
    on the machine it happened to run on is the defect either way, and the file extension is the only thing
    in the scaffold that knows which host the file is for.

    THE TWO HALVES ARE NOT EQUALLY WELL EVIDENCED, and this docstring says so rather than implying they
    are. The shell half is measured: a shim written with CRLF does not launch at all on this host - the
    kernel reads `bash\r` as the interpreter name and reports "No such file or directory"; the test beside
    it runs exactly that. The batch half is this repository's own standing claim, carried in
    `.gitattributes` (`*.cmd text eol=crlf`) and in `tests/test_launch_cmd.py`: cmd.exe mis-parses the
    multi-line `if (...)` blocks the launcher is built from when the file is LF-only. That claim is
    inherited, not reproduced - there is no Windows here to shoot it at. What is reproduced is the
    inconsistency: the kernel keeps that promise for its OWN `simplon.cmd` through `.gitattributes`, and a
    scaffolded product is handed no `.gitattributes` at all.

    So the pin lives in `write` rather than in a `.gitattributes` shipped alongside: the bytes were wrong
    where they were written, and a file that only takes effect once the product is in git would leave the
    scaffold itself producing whatever its host had.
    """
    return CRLF if rel.endswith(_BATCH_SUFFIXES) else LF


#: The one line of a rendered shell launcher that names the block dir (`launch.sh.j2`).
_ORCH_LINE = re.compile(r'^LAUNCH_ORCH_DIR="\$ROOT/(?P<dir>[^"]+)"\s*$', re.MULTILINE)


def launcher_orch_dir(name: str, target: Path, asked: str | None, *, who: str = INIT_ROUTE) -> str:
    """The block dir the product's EXISTING shell launcher names, for `--launchers-only` (si#407).

    READ, NOT ASKED FOR, and the measurement is why: two of seven launchers in this family (agile-cockpit,
    simplon) sit on `deploy/orchestrator` rather than the default, and a re-render that forgot `--orch-dir`
    would write a launcher pointing at a block that is not there - and say it had succeeded. So the line
    the last render wrote is the source. `asked` is an `--orch-dir` on the same command line: equal to the
    line it changes nothing, and a different one is the block's new place once the block is there and gone from the old
    one (`_moved_to`, si#1366). A launcher without the line - absent, or hand-written - is refused too: there is
    nothing to read, and a default would be the guess this function exists not to make. `who` is the
    command a refusal speaks for (si#690): `support launchers` reaches this too."""
    shim = target / shim_relpath(name)
    if not shim.is_file():
        raise ValueError(f"{who}: there is no {shim.name} under {target} to re-render; "
                         f"scaffold the product with `simplon init` first")
    found = _ORCH_LINE.search(shim.read_text(encoding="utf-8"))
    if found is None:
        raise ValueError(f"{who}: {shim.name} carries no `LAUNCH_ORCH_DIR=\"$ROOT/...\"` "
                         f"line, so the block it launches cannot be read off it; add that line with the "
                         f"block's folder and run this again")
    current = validate_orch_dir(found.group("dir"))
    wanted = current if asked is None else validate_orch_dir(asked)
    return current if wanted == current else _moved_to(wanted, current, target, f"{who}: --orch-dir says {asked!r} and "
                                                       f"{shim.name} launches {current!r}")


def _moved_to(wanted: str, current: str, target: Path, contradiction: str) -> str:
    """`wanted`, when the block was moved there from `current`; ValueError with the way out otherwise (si#1366).

    THE PRODUCT MOVES THE FOLDER, with `git mv`, and this only follows: the block is the product's. Its
    `requirements.txt` says where it is, since every block has one and a `.venv` git ignores stays behind. In both
    places, or in neither, which one was meant is a guess."""
    there, here = ((target / block / "requirements.txt").is_file() for block in (wanted, current))
    if there and not here:
        return wanted
    if here and not there:
        raise ValueError(f"{contradiction}, where the block still is; drop --orch-dir to keep it there, or move it with "
                         f"`mkdir -p {posixpath.dirname(wanted) or '.'} && git mv {current} {wanted}` and run this again")
    raise ValueError(f"{contradiction}, and {'both hold' if there else 'neither holds'} a requirements.txt, so which one "
                     f"is the block is a guess; leave it in one of them and run this again")


def _document(name: str, target: Path, who: str) -> tuple[object, Path]:
    """The raw manifest of the product `name` at `target` and the file a person edits, or None for the document
    when there is none. A firn model is a manifest too (si#1333): its text comes from the one start there is."""
    path = target / f"{name}.yaml"
    product = context.ProductContext(name=name, root=target, manifest_path=path)
    try:
        if product.from_model():
            path = context.model_path(name, target) or path
            return product.in_these_words(yaml.load(product.manifest_text(), Loader=yamlkeys.UniqueKeyLoader) or {}), path
        if not path.is_file():
            return None, path
        with path.open(encoding="utf-8") as stream:
            return product.in_these_words(yaml.load(stream, Loader=yamlkeys.UniqueKeyLoader) or {}), path
    except context.ManifestUnreadable as unreadable:
        raise ValueError(f"{who}: {unreadable}") from None
    except yaml.YAMLError as exc:
        raise ValueError(f"{who}: cannot read {path}: {exc}") from exc


def launcher_env_pass(name: str, target: Path, *, who: str = INIT_ROUTE) -> tuple[str, ...]:
    """The names `<product>.yaml` at `target` passes through (its commands' `env: pass:`, si#492, and what
    the kernel derives for a `deploy:up`/`deploy:down`/`deploy:carrier` command, si#810/si#812), for the launchers
    `--launchers-only` renders. The manifest is READ, never written. One that is not there yields
    no names - the scaffold writes it beside the launchers, so a checkout without it has nothing to say - and
    one that is broken is refused the way the kernel's loader refuses it, with the same sentence."""
    return _launcher_names(name, target, launcherenv.declared, who=who)


def launcher_left_out(name: str, target: Path, *, who: str = INIT_ROUTE) -> tuple[str, ...]:
    """The derived names the launchers `--launchers-only` renders cannot forward (si#824), for it to name."""
    return _launcher_names(name, target, launcherenv.left_out, who=who)


def _launcher_names(name: str, target: Path, reader: Callable[..., tuple[str, ...]], *,
                    who: str) -> tuple[str, ...]:
    """`reader` (`launcherenv.declared` or `left_out`) over `<product>.yaml` at `target`, with the deploy
    commands' derivation; () when there is no manifest to read."""
    data, path = _document(name, target, who)
    if not isinstance(data, dict):
        return ()
    from simplon.tasks import deploy     # si#810/si#812: what the deploy commands read, derived from the manifest

    return reader(data, str(path), derive=lambda command: deploy.variables_read(data, command), product=name)


def launcher_estates_var(name: str, target: Path, *, who: str = INIT_ROUTE) -> str:
    """The variable `<product>.yaml` at `target` names in `cd: estates: env_var:` (si#883), for the launchers
    to mount the operator's directory on the container route; "" when there is no manifest, no section or no
    variable. READ, never written; a broken section is refused with the loader's own sentence."""
    from simplon.adapters import estates

    data, path = _document(name, target, who)
    if not isinstance(data, dict):
        return ""
    spec = estates.declared(data)
    return spec.env_var if spec is not None else ""


def launcher_python_roots(name: str, target: Path, *, who: str = INIT_ROUTE) -> tuple[str, ...]:
    """The further import roots the manifest at `target` declares (`layout: python_roots:`, si#1053). One that is not
    there is refused: python passes over a missing root in silence, and the import that fails names a module and no path."""
    data, path = _document(name, target, who)
    roots = layout.declared(data, str(path)).python_roots if isinstance(data, dict) else ()
    for root in roots:
        if not (target / root).is_dir():
            raise ValueError(f"{who}: {path}: `layout: python_roots:` names {root}, and there is no such directory under "
                             f"{target}")
    return roots


def launcher_templated(name: str, target: Path, orch_dir: str | None = None, *, who: str = INIT_ROUTE) -> bool:
    """Whether the launchers `--launchers-only` renders take the templated python root (si#936 R9, R10).

    THE BLOCK ON DISK WINS when `orch_dir` is given and it holds one shape: Python under `<orch>/src/python` is
    the untemplated shape (any package: one that names its own modules by `impl:` may have deleted
    `orchestrator`, si#671), `<orch>/orchestrator` the templated one. Files decide, not directories, so a
    `__pycache__` git left behind does not make this checkout render differently from a fresh clone. A product sets `template: 1` before it
    moves its orchestrator (netctl does), and a re-render in between must not break the launcher. With neither
    on disk the manifest decides.

    The manifest: whether `<product>.yaml` at `target` declares `layout: template: 1` (si#936 R9):
    the python import root the launchers name follows that shape, so a re-render has to learn it from the
    manifest rather than assume. READ, never written; no manifest, or one that does not declare it, is the
    pre-template shape, so such a product's launchers re-render byte for byte as before."""
    if orch_dir is not None:
        for shape, templated in (("src/python", False), ("orchestrator", True)):
            if any((target / orch_dir / shape).rglob("*.py")):
                return templated
    data, path = _document(name, target, who)
    return isinstance(data, dict) and layout.declared(data, str(path)).templated


def write_launchers(name: str, target: Path, orch_dir: str, *, who: str = INIT_ROUTE) -> dict[str, str]:
    """Write ONLY the two launchers (si#407) and say, per file, what happened: `unchanged`, `replaced` or
    `written`. Overwrites without `force` - re-rendering them is the whole request - and touches nothing
    else, the manifest and `requirements.txt` above all, which is what `--force` costs today.
    The union of the commands' `env: pass:` lists is read and rendered into both (si#467, si#492)."""
    shim = shim_relpath(name)
    outcome: dict[str, str] = {}
    for rel, encoded in launcher_bytes(name, target, orch_dir, who=who).items():
        path = target / rel
        if path.is_file() and path.read_bytes() == encoded:
            outcome[rel] = "unchanged"
            continue
        outcome[rel] = "replaced" if path.exists() else "written"
        path.write_bytes(encoded)
        path.chmod(0o755 if rel == shim else 0o644)
    return outcome


def launcher_bytes(name: str, target: Path, orch_dir: str, *, who: str = INIT_ROUTE) -> dict[str, bytes]:
    """The two launchers `write_launchers` writes under `target`, byte for byte with their line endings,
    as {relative path -> bytes}, the shell launcher first. Writes nothing: `support launchers --check`
    (si#690) compares the tree with exactly what a re-render would put there.

    The launchers alone, not the whole skeleton `bootstrap.render` produces: they carry none of its
    `@@...@@` placeholders, so they need no kernel pin, and a checkout whose version names no release
    still re-renders and checks them."""
    product = validate_product_name(name)
    block = validate_orch_dir(orch_dir)
    env_pass = launcher_env_pass(product, target, who=who)
    templated = launcher_templated(product, target, orch_dir, who=who)
    estates_var = launcher_estates_var(product, target, who=who)
    module = entry_module(target, block)
    roots = launcher_python_roots(product, target, who=who)
    return {rel: _render_launcher(product, template, block, env_pass, templated, estates_var, module, roots)
                 .replace("\n", newline_for(rel)).encode("utf-8")
            for rel, template in ((shim_relpath(product), "launch.sh.j2"), (f"{product}.cmd", "launch.cmd.j2"))}


def generate(check: bool = False) -> int:
    """Re-render the product's two launchers from the kernel's templates, and write the lock they install by when it does not
    fit (`pythonlock`, si#1403); `--check` reports drift, writes nothing.

    `--check` returns 1 when a launcher differs from what `simplon init --launchers-only` would render,
    with the diff, and ALSO when one is missing: a launcher nobody committed is drift, not nothing to check.
    A launcher the kernel cannot re-render (no `LAUNCH_ORCH_DIR` line to read the block dir off) is 1 with
    the reason, never 0.
    """
    ctx = context.current()
    typed = f"{context.launcher(ctx.name)} support launchers"
    try:
        orch_dir = launcher_orch_dir(ctx.name, ctx.root, None, who=typed)
        if not check:
            for rel, what in write_launchers(ctx.name, ctx.root, orch_dir, who=typed).items():
                log.ok(f"{rel} {what}" + (" - commit it" if what != "unchanged" else ""))
            # si#824, as `--launchers-only` says it: a derived name off the list is said at the render.
            for name in launcher_left_out(ctx.name, ctx.root, who=typed):
                log.warn(launcherenv.cannot_carry(name))
            return pythonlock.bring_up_to_date(ctx.name, ctx.root, orch_dir, check=False, typed=typed)
        expected = launcher_bytes(ctx.name, ctx.root, orch_dir, who=typed)
    except ValueError as exc:
        log.error(str(exc))
        return 1

    drifted = False
    for rel, want in expected.items():
        path = ctx.root / rel
        if not path.is_file():
            log.error(f"{rel} is missing - render it with `{typed}`")
            drifted = True
            continue
        have = path.read_bytes()
        if have == want:
            log.ok(f"{rel} agrees with the kernel's launcher template")
            continue
        drifted = True
        expected_ending = "CRLF" if want.count(b"\r\n") else "LF"
        if have.replace(b"\r\n", b"\n") == want.replace(b"\r\n", b"\n"):
            log.error(f"{rel} differs from the kernel's launcher template only in its line endings "
                      f"(it must carry {expected_ending}) - re-render it with `{typed}`")
            continue
        log.error(f"{rel} differs from the kernel's launcher template - re-render it with `{typed}`")
        print("".join(difflib.unified_diff(
            have.decode("utf-8", "replace").replace("\r\n", "\n").splitlines(keepends=True),
            want.decode("utf-8").replace("\r\n", "\n").splitlines(keepends=True),
            fromfile=f"{rel} (in the tree)", tofile=f"{rel} (rendered)")))
    stale = pythonlock.bring_up_to_date(ctx.name, ctx.root, orch_dir, check=True, typed=f"{context.launcher(ctx.name)} support launchers")
    return 1 if drifted else stale

@echo off
setlocal
rem simplon.cmd - the Windows entry point. Same parameters and the same
rem exec contract as simplon.sh; only the path separators differ.
rem
rem TWO ROUTES TO ONE CLI (si#199/si#201), the same pair the .sh offers: the
rem kernel is either Python in a venv on this host or a container, chosen with
rem DELIVERY_ROUTE and defaulting to `auto`. The container half of this file is
rem INHERITED rather than driven - there was no Windows on the machine si#201
rem was built on - and the two places it cannot be the .sh's are named where
rem they occur, below.
rem
rem The ensurepip/apt provisioning simplon.sh carries has no counterpart
rem here: the python.org and Store installers both ship a working venv module,
rem and there is no package manager to drive without a prompt. What DOES apply
rem is the broken-venv rebuild - an interrupted first run leaves the same
rem python-without-pip directory on any platform.

set "LAUNCH_PRODUCT=simplon"
set "LAUNCH_ROOT=%~dp0"
if "%LAUNCH_ROOT:~-1%"=="\" set "LAUNCH_ROOT=%LAUNCH_ROOT:~0,-1%"
set "LAUNCH_ORCH_DIR=%LAUNCH_ROOT%\src\python\orchestrator"
rem What both routes run: the product's own package, or `simplon.cli.product`, the kernel's entry point for a
rem product that has none (si#671). Written by the render, never decided here.
set "LAUNCH_MODULE=orchestrator"
rem The PUBLISHED KERNEL IMAGE this checkout runs on the container route (si#200), as a plain
rem line a shell can read before any Python exists. A checkout with no such file, or one whose
rem file carries no reference, has no container route.
set "LAUNCH_IMAGE_PIN=%LAUNCH_ROOT%\deploy\image\image.pin"
rem THE NAMES THIS PRODUCT'S COMMANDS PASS THROUGH, the union of their `env: pass:` lists (si#467, si#492),
rem written here by `simplon init` because this file reads no YAML. The container route forwards each one BY NAME (`-e NAME`,
rem never a value) and only when it is defined here, so a name unset here stays unset there. The kernel
rem compares this list with the manifest on that route; after editing the list, re-render with
rem `simplon init --dir . --launchers-only`.
set "LAUNCH_ENV_PASS=GH_APP_TOKEN RELEASE_TAG_TOKEN"
rem THE VARIABLE NAMING THE OPERATOR'S ESTATE DIRECTORY, `cd: estates: env_var:` (si#883); empty when the
rem manifest names none. Forwarded by name below and NOT mounted, as the caches are not: a drive-letter `-v`
rem source is the undriven gap. The kernel refuses it by name rather than reading a path it cannot see.
set "LAUNCH_ESTATES_VAR="

set "VENV=%LAUNCH_ORCH_DIR%\.venv"
set "REQ=%LAUNCH_ORCH_DIR%\requirements.txt"
rem The same packages with version and sha256 (si#1403), which the kernel writes and the install goes by when it is there;
rem and the one command that may run while that file does not fit, because it writes it.
set "LOCK=%LAUNCH_ORCH_DIR%\requirements.lock"
set "WRITES_LOCK="
if "%~1 %~2"=="support launchers" if "%~3"=="" set "WRITES_LOCK=1"
if "%~1 %~2 %~3"=="--no-tui support launchers" if "%~4"=="" set "WRITES_LOCK=1"
set "VPY=%VENV%\Scripts\python.exe"
set "VPIP=%VENV%\Scripts\pip.exe"

rem WHERE THE ORCHESTRATOR IS EXPECTED - the same three paths simplon.sh checks, before anything
rem is provisioned, and for the same measured reason (#24): without it a missing block is either
rem manufactured by `python -m venv` or reported as "No module named orchestrator" with no path in the
rem message. The three `set` lines are separate statements, so the value is already there when the
rem block below is parsed - no delayed expansion needed.
set "ORCH_MISSING="
if not exist "%LAUNCH_ORCH_DIR%\" set "ORCH_MISSING=%LAUNCH_ORCH_DIR%"
if not defined ORCH_MISSING if not exist "%REQ%" set "ORCH_MISSING=%REQ%"
if not defined ORCH_MISSING if not exist "%LAUNCH_ORCH_DIR%\%LAUNCH_MODULE%\" set "ORCH_MISSING=%LAUNCH_ORCH_DIR%\%LAUNCH_MODULE%"
if defined ORCH_MISSING (
    >&2 echo simplon: no orchestrator here.
    >&2 echo simplon:   LAUNCH_ORCH_DIR = %LAUNCH_ORCH_DIR%
    >&2 echo simplon:   missing         = %ORCH_MISSING%
    >&2 echo simplon: the block holds requirements.txt and orchestrator. If it moved,
    >&2 echo simplon: point LAUNCH_ORCH_DIR ^(above, in this file^) at it, or write it again with
    >&2 echo simplon:   simplon init simplon --dir . --orch-dir ^<dir^> --force
    >&2 echo simplon: If the package was deleted on purpose, render the launchers again; they then run
    >&2 echo simplon: simplon.cli.product:
    >&2 echo simplon:   simplon init simplon --dir . --launchers-only
    exit /b 1
)


rem --- WHICH ROUTE ---------------------------------------------------------------------------------
rem
rem `venv` is what this launcher has always done. `container` runs the pinned kernel image with this
rem checkout bind-mounted at /src. `auto`, the default, prefers the venv, so a host with a python keeps
rem the behaviour it had before si#201.
if not defined DELIVERY_ROUTE set "DELIVERY_ROUTE=auto"
set "ROUTE_OK="
if /i "%DELIVERY_ROUTE%"=="venv" set "ROUTE_OK=1"
if /i "%DELIVERY_ROUTE%"=="container" set "ROUTE_OK=1"
if /i "%DELIVERY_ROUTE%"=="auto" set "ROUTE_OK=1"
if /i "%DELIVERY_ROUTE%"=="inside" set "ROUTE_OK=1"
if not defined ROUTE_OK (
    >&2 echo simplon: DELIVERY_ROUTE is "%DELIVERY_ROUTE%"; it is one of venv, container, auto, inside
    exit /b 1
)
rem A RETIRED VARIABLE IS REFUSED HERE, BEFORE ANY ROUTE (si#1224): the container route forwards neither
rem name, so the kernel would never hear it. Rendered from `estates.RETIRED`.
if defined SIMPLON_ESTATE (
    >&2 echo simplon: SIMPLON_ESTATE is retired ^(si#1224^): the estate a run names is DELIVERY_ESTATE now, which every launcher forwards with the rest of DELIVERY_*. Set DELIVERY_ESTATE, or give --estate after the group, and unset SIMPLON_ESTATE
    exit /b 1
)
if defined SIMPLON_ESTATE_FILE (
    >&2 echo simplon: SIMPLON_ESTATE_FILE is retired ^(si#1224^): the file an estate resolves to is DELIVERY_ESTATE_FILE now, and the kernel sets it itself for the estate of the run. Unset SIMPLON_ESTATE_FILE
    exit /b 1
)

rem ALREADY INSIDE THE KERNEL CONTAINER - the value a user never types, set by the container route on the
rem way in so that an AGGREGATE command's nested launcher call stays in this container instead of
rem deciding the route again. That branch runs on Linux whichever launcher started the container, so it
rem is here only for completeness of the contract.
rem
rem ONE LINE FOR THE CALL AND THE END (si#974), here and at the two other calls below: cmd.exe reads a batch file line by
rem line from a byte offset, and `support launchers` rewrites this very file, so nothing may be left to read
rem once Python returns. `exit /b` without a number, because a value named on that line would be read before the call;
rem it leaves the call's own exit code standing.
if /i "%DELIVERY_ROUTE%"=="inside" python -u -m %LAUNCH_MODULE% %* & exit /b

rem THE PIN, READ WITHOUT PYTHON - the whole reason si#200 put the image reference in a plain file
rem rather than under a manifest key. findstr drops comment and blank lines; the first line left is the
rem reference.
set "KERNEL_IMAGE="
if exist "%LAUNCH_IMAGE_PIN%" (
    for /f "usebackq delims=" %%L in (`findstr /r /v /c:"^[ 	]*#" /c:"^[ 	]*$" "%LAUNCH_IMAGE_PIN%"`) do (
        if not defined KERNEL_IMAGE set "KERNEL_IMAGE=%%L"
    )
)

if /i "%DELIVERY_ROUTE%"=="auto" (
    where python >nul 2>&1
    if errorlevel 1 ( set "DELIVERY_ROUTE=container" ) else ( set "DELIVERY_ROUTE=venv" )
)

if /i not "%DELIVERY_ROUTE%"=="container" goto :venv_route

rem --- THE CONTAINER ROUTE -------------------------------------------------------------------------
rem
rem UNDRIVEN, and this file says so rather than implying otherwise. There is no Windows on the machine
rem si#201 was built on, so what follows is the shell half of the same route translated into batch, held
rem against the .sh by tests/test_launch_container.py for the things that CAN be checked without a
rem Windows - the same parameters, the same mount destinations, the same environment names - and
rem inherited for the rest. That is the evidence split this repository already keeps for the CRLF policy
rem in `simplon.cli.bootstrap.newline_for`.
if not defined KERNEL_IMAGE (
    >&2 echo simplon: the container route needs a published kernel image, and
    >&2 echo simplon:   %LAUNCH_IMAGE_PIN%
    >&2 echo simplon: names none. Until one is published and pinned there, this checkout has no
    >&2 echo simplon: container route; DELIVERY_ROUTE=venv is the one that works.
    exit /b 1
)
where docker >nul 2>&1
if errorlevel 1 (
    >&2 echo simplon: the container route needs the docker CLI, which is not on PATH.
    exit /b 1
)

rem THE BLOCK DIR IN THE CONTAINER'S COORDINATES. Substituted rather than derived, unlike the .sh: cmd
rem strips a prefix off a variable only through delayed expansion, and the file already carries the block
rem dir in two spellings for exactly that class of reason (see `_render_launcher`).
set "ORCH_IN_SRC=/src/src/python/orchestrator"

rem THE HOST ROOT IS A DRIVE PATH HERE, AND THE KERNEL CANNOT USE IT YET. `%LAUNCH_ROOT%` is `C:\...`,
rem and the kernel reading it back is running in a LINUX container, where nothing joins a drive-letter
rem path onto a POSIX one - so `simplon.adapters.hostpath` refuses it BY NAME and says to use DELIVERY_ROUTE=venv.
rem That is the third and largest of this file's undriven gaps, and it is stated rather than papered
rem over: what Docker Desktop's daemon accepts as a `-v` source from inside a Linux container is a
rem measurement, and there was no Windows to take it on. Until somebody does, the Windows container route
rem reaches the CLI and refuses at the first command that mounts anything.
rem
rem THE SOCKET. On Windows the engine is a named pipe, but a LINUX container reaches it through the
rem socket Docker Desktop keeps inside its own VM, which is why this is the same path the .sh mounts and
rem not //./pipe/docker_engine - that pipe is for Windows containers. Inherited, not driven.
set "DOCKER_ARGS=--rm --init -i"
rem THE LABEL, AND ONLY THE LABEL, of si#412's lifecycle. The .sh names its container and traps INT/TERM
rem to stop it, because a docker client that dies stops nothing; cmd.exe has no trap to run, so a name
rem here would be a name nobody stops by. What it can carry is `simplon.run=<product>`, the label the kernel
rem puts on every container it starts, so `docker ps --filter label=simplon.run=<product>` finds what a
rem cancelled Windows run left. Whether Docker Desktop's client forwards a console Ctrl-C to the
rem container through `--init` is not measured: there was no Windows to take it on.
set "DOCKER_ARGS=%DOCKER_ARGS% --label simplon.run=%LAUNCH_PRODUCT%"
if defined DELIVERY_CONTAINER_TTY set "DOCKER_ARGS=%DOCKER_ARGS% -t"
set "DOCKER_ARGS=%DOCKER_ARGS% -v /var/run/docker.sock:/var/run/docker.sock"
set "DOCKER_ARGS=%DOCKER_ARGS% -v "%LAUNCH_ROOT%:/src" -w /src"

rem NO --user, and that is the same decision `simplon.adapters.docker.user_args` already takes for every toolchain
rem container: a Windows bind mount carries no ownership to get wrong, and there is no host uid to map.
rem NO -t BY DEFAULT either, and this is the one place the two launchers really differ. cmd.exe cannot
rem answer whether it has a terminal, and `docker run -t` without one fails outright with "the input
rem device is not a TTY" - so a wrong guess breaks every piped and every CI run, while the cost of not
rem guessing is only that the TUI degrades to the headless renderer it already falls back to. Set
rem DELIVERY_CONTAINER_TTY=1 at an interactive prompt to get the TUI.

rem THE HOST PATH OF THE MOUNT, which is the whole of si#201: the kernel is about to start sibling
rem containers through that socket, and the daemon resolves their `-v` sources against the HOST.
set "DOCKER_ENV=-e "DELIVERY_HOST_ROOT=%LAUNCH_ROOT%" -e DELIVERY_HOST_SYSTEM=Windows -e DELIVERY_MOUNT_ROOT=/src"
set "DOCKER_ENV=%DOCKER_ENV% -e DELIVERY_ROUTE=inside"
set "DOCKER_ENV=%DOCKER_ENV% -e "LAUNCH_PRODUCT=%LAUNCH_PRODUCT%" -e LAUNCH_ROOT=/src"
set "DOCKER_ENV=%DOCKER_ENV% -e "LAUNCH_ORCH_DIR=%ORCH_IN_SRC%" -e "LAUNCH_MODULE=%LAUNCH_MODULE%""
rem The pin file in the container's coordinates, so a refusal can name the image (si#344). Spelled from the
rem same default LAUNCH_IMAGE_PIN carries above: a hand-moved pin has to be moved here too.
set "DOCKER_ENV=%DOCKER_ENV% -e LAUNCH_IMAGE_PIN=/src/deploy/image/image.pin"
set "DOCKER_ENV=%DOCKER_ENV% -e "PYTHONPATH=%ORCH_IN_SRC%""
set "DOCKER_ENV=%DOCKER_ENV% -e PYTHONUSERBASE=/src/build/container/python -e HOME=/tmp"
rem THE DOWNLOAD CACHE IS OFF ON THIS ROUTE (si#600). The `.sh` mounts the host's cache at /cache/dist;
rem this file does not, because a drive-letter `-v` source is the undriven gap above and there was no
rem Windows to measure it on. Without a mount the cache would live in the container and die with it, so
rem the kernel is told `off` - its fetch line then says the cache is off instead of claiming a store.
set "DOCKER_ENV=%DOCKER_ENV% -e DELIVERY_DIST_CACHE=off"

rem WHICH VARIABLES CROSS: the kernel's own namespace, this product's, and the handful a CI runner
rem speaks. The venv route inherits the caller's whole environment and this one inherits nothing, so the
rem set is named rather than left to be discovered.
for /f "usebackq tokens=1 delims==" %%N in (`set DELIVERY_ 2^>nul`) do call :forward %%N
for /f "usebackq tokens=1 delims==" %%N in (`set SIMPLON_ 2^>nul`) do call :forward %%N
for %%N in (CI NO_COLOR TERM TZ GITHUB_TOKEN GH_TOKEN GITHUB_ACTIONS GITHUB_ACTOR GITHUB_API_URL GITHUB_REF GITHUB_REPOSITORY GITHUB_RUN_ID GITHUB_SERVER_URL) do call :forward %%N
for %%N in (%LAUNCH_ESTATES_VAR%) do call :forward %%N
rem A COMMAND'S PASSED NAMES GO ON THE KERNEL'S LINE ALONE (si#757), collected apart in DOCKER_PASS: the
rem install below resolves third-party packages, and a token one command declares has no business there.
set "DOCKER_PASS="
for %%N in (%LAUNCH_ENV_PASS%) do call :pass %%N
rem What this file was rendered to pass, as names, so the kernel can tell a stale launcher from an unset
rem variable (si#467).
set "DOCKER_ENV=%DOCKER_ENV% -e "DELIVERY_ENV_PASS=%LAUNCH_ENV_PASS%""
rem And the fixed names it was rendered to forward (si#1156).
set "DOCKER_ENV=%DOCKER_ENV% -e "DELIVERY_FORWARDED=CI NO_COLOR TERM TZ GITHUB_TOKEN GH_TOKEN GITHUB_ACTIONS GITHUB_ACTOR GITHUB_API_URL GITHUB_REF GITHUB_REPOSITORY GITHUB_RUN_ID GITHUB_SERVER_URL""

rem THE PRODUCT'S OWN ORCHESTRATOR DEPENDENCIES, on the same condition the venv route uses. The image
rem carries the KERNEL and nothing of any product (si#200/si#121), so this checkout still provides its
rem own - into the mount under build/, never into the venv, because the two routes' interpreters differ
rem and a venv built by one is a broken interpreter symlink to the other.
set "CDEPS=%LAUNCH_ROOT%\build\container\python"
rem AN INSTALL COUNTS FOR THE IMAGE IT WAS MADE UNDER (si#1429), which .deps-image names: the stamps go when that is not this
rem one. The .sh has the reasons.
set "DEPS_IMAGE="
if exist "%CDEPS%\.deps-image" for /f "usebackq delims=" %%L in ("%CDEPS%\.deps-image") do set "DEPS_IMAGE=%%L"
if not "%DEPS_IMAGE%"=="%KERNEL_IMAGE%" del /q "%CDEPS%\.deps-hashed" "%CDEPS%\.deps-stamp" 2>nul
rem Two stamps, si#1403: .deps-hashed for an install by the lock, .deps-stamp for one by version, which is also all an older
rem launcher knows. The two bars after the check mean "not 0": `if errorlevel 1` would let the negative code of a crash
rem pass for an install that is not due.
python -c "import os,sys; j=os.path.join; t=os.path.getmtime; d,r,k=sys.argv[1:4]; v,h=j(d,'.deps-stamp'),j(d,'.deps-hashed'); l=os.path.isfile(k); s=h if l else v; sys.exit(0 if os.path.isfile(s) and t(s)>=t(r) and not (l and (os.path.isfile(v) or t(k)>t(s))) else 1)" "%CDEPS%" "%REQ%" "%LOCK%" 2>nul || (
    rem si#1403: with a lock into an empty directory, so that what stands there is what the lock names; what the image itself
    rem brings is there either way. Asked first: 10 means that this very lock was installed there and only the files are
    rem newer, so it stays; 0 means make room; all else said why nothing is touched.
    if exist "%LOCK%" if exist "%CDEPS%" (
        set "LAUNCH_ROOM=1"
        docker run %DOCKER_ARGS% %DOCKER_ENV% "%KERNEL_IMAGE%" python -I -c "import hashlib,os,signal,subprocess,sys; from pathlib import Path as P; signal.signal(2,signal.SIG_DFL); through,prod,req,lock,writes,place=sys.argv[1:7]; cmd=sys.argv[7:]; again='./'+prod+'.sh support launchers'; tell=lambda s: print(prod+': '+s,file=sys.stderr); there=os.path.isfile(lock); raw=P(lock).read_bytes() if there else b''; heard=[]; hear=lambda p: ([(sys.stderr.write(l),heard.append(l)) for l in p.stderr],p.wait())[1]; pip=lambda *a: hear(subprocess.Popen([sys.executable,'-I','-c',through,prod,*cmd,*a],stderr=subprocess.PIPE,text=True,errors='replace')); at=lambda p: os.path.normpath(os.path.join(os.path.dirname(lock),p)); own=lambda p: hashlib.sha256(chr(10).join(s for s in (l.strip() for l in P(p).read_text('utf-8','replace').splitlines()) if s and s[0] not in '#').encode()).hexdigest() if os.path.isfile(p) else ''; read=[l.split(None,3)[2:] for l in raw.decode('utf-8','replace').splitlines() if l.startswith('# read ')]; off=[at(p) for s,p in read if not own(at(p))==s] if read else [req]; there and off and not writes and (tell(lock+' was not written for '+off[0]+' as it is now, so nothing is installed. Run '+again+', which writes it again, look at what changed, and commit both'),sys.exit(1)); mark=lambda n: os.path.join(place,n); stamps=[n for n in map(mark,('.deps-stamp','.deps-hashed')) if os.path.isfile(n)]; keep=there and not off and stamps==[mark('.deps-hashed')] and P(stamps[0]).read_bytes()==raw; trees=[p for s,p in read if os.path.basename(p) in ('pyproject.toml','setup.py')]; keep and not cmd and (trees or os.utime(stamps[0]),sys.exit(10)); cmd or min(sys.version_info[:2],(3, 11))==(3, 11) or (tell(sys.executable+' is '+'.'.join(str(n) for n in sys.version_info[:2])+', and simplon needs Python 3.11 or newer, so no new environment is made and nothing was removed. Put a newer one first on PATH'),sys.exit(1)); cmd or sys.exit(0); keep or [os.remove(n) for n in stamps]; there or tell('there is no '+lock+', so pip installs by version and not by checksum. '+again+' writes it; commit it'); there and off and tell(lock+' was not written for '+off[0]+' as it is now, so this one command runs with packages installed by version, and writes it again'); there and not off or sys.exit(pip('-r',req)); P(mark('.installing.lock')).write_bytes(raw); code=0 if keep else pip('--require-hashes','-r',mark('.installing.lock')); code and not code==78 and tell('nothing was installed: a package named above has other bytes than '+lock+' says. Do not write that file again to get past it: find out first where those bytes come from' if 'DO NOT MATCH THE HASHES' in ''.join(heard) else 'pip did not install what '+lock+' names, for the reason above. The head of that file says which platforms and versions of Python it is for'); code and sys.exit(code); code=0 if keep and not trees else subprocess.call([*cmd,'--no-index','--no-deps','--no-build-isolation','-r',req]); code and tell('a package of the checkout was not installed, for the reason above' if keep else lock+' does not hold everything '+req+' asks for. Run '+again+', which writes it again'); sys.exit(code or 10)" "" "simplon" "%ORCH_IN_SRC%/requirements.txt" "%ORCH_IN_SRC%/requirements.lock" "%WRITES_LOCK%" /src/build/container/python || (
            if errorlevel 11 exit /b 1
            if not errorlevel 10 exit /b 1
            set "LAUNCH_ROOM="
        )
        if defined LAUNCH_ROOM (
            del /q "%CDEPS%\.deps-hashed" 2>nul
            if exist "%CDEPS%" rmdir /s /q "%CDEPS%"
            if exist "%CDEPS%" (
                >&2 echo simplon: %CDEPS% cannot be removed whole: a file in it may be in use. Close what uses it and run again.
                exit /b 1
            )
        )
    )
)
python -c "import os,sys; j=os.path.join; t=os.path.getmtime; d,r,k=sys.argv[1:4]; v,h=j(d,'.deps-stamp'),j(d,'.deps-hashed'); l=os.path.isfile(k); s=h if l else v; sys.exit(0 if os.path.isfile(s) and t(s)>=t(r) and not (l and (os.path.isfile(v) or t(k)>t(s))) else 1)" "%CDEPS%" "%REQ%" "%LOCK%" 2>nul || (
    set "LAUNCH_HOW=.deps-stamp"
    if not exist "%CDEPS%" mkdir "%CDEPS%"
    docker run %DOCKER_ARGS% %DOCKER_ENV% "%KERNEL_IMAGE%" python -I -c "import hashlib,os,signal,subprocess,sys; from pathlib import Path as P; signal.signal(2,signal.SIG_DFL); through,prod,req,lock,writes,place=sys.argv[1:7]; cmd=sys.argv[7:]; again='./'+prod+'.sh support launchers'; tell=lambda s: print(prod+': '+s,file=sys.stderr); there=os.path.isfile(lock); raw=P(lock).read_bytes() if there else b''; heard=[]; hear=lambda p: ([(sys.stderr.write(l),heard.append(l)) for l in p.stderr],p.wait())[1]; pip=lambda *a: hear(subprocess.Popen([sys.executable,'-I','-c',through,prod,*cmd,*a],stderr=subprocess.PIPE,text=True,errors='replace')); at=lambda p: os.path.normpath(os.path.join(os.path.dirname(lock),p)); own=lambda p: hashlib.sha256(chr(10).join(s for s in (l.strip() for l in P(p).read_text('utf-8','replace').splitlines()) if s and s[0] not in '#').encode()).hexdigest() if os.path.isfile(p) else ''; read=[l.split(None,3)[2:] for l in raw.decode('utf-8','replace').splitlines() if l.startswith('# read ')]; off=[at(p) for s,p in read if not own(at(p))==s] if read else [req]; there and off and not writes and (tell(lock+' was not written for '+off[0]+' as it is now, so nothing is installed. Run '+again+', which writes it again, look at what changed, and commit both'),sys.exit(1)); mark=lambda n: os.path.join(place,n); stamps=[n for n in map(mark,('.deps-stamp','.deps-hashed')) if os.path.isfile(n)]; keep=there and not off and stamps==[mark('.deps-hashed')] and P(stamps[0]).read_bytes()==raw; trees=[p for s,p in read if os.path.basename(p) in ('pyproject.toml','setup.py')]; keep and not cmd and (trees or os.utime(stamps[0]),sys.exit(10)); cmd or min(sys.version_info[:2],(3, 11))==(3, 11) or (tell(sys.executable+' is '+'.'.join(str(n) for n in sys.version_info[:2])+', and simplon needs Python 3.11 or newer, so no new environment is made and nothing was removed. Put a newer one first on PATH'),sys.exit(1)); cmd or sys.exit(0); keep or [os.remove(n) for n in stamps]; there or tell('there is no '+lock+', so pip installs by version and not by checksum. '+again+' writes it; commit it'); there and off and tell(lock+' was not written for '+off[0]+' as it is now, so this one command runs with packages installed by version, and writes it again'); there and not off or sys.exit(pip('-r',req)); P(mark('.installing.lock')).write_bytes(raw); code=0 if keep else pip('--require-hashes','-r',mark('.installing.lock')); code and not code==78 and tell('nothing was installed: a package named above has other bytes than '+lock+' says. Do not write that file again to get past it: find out first where those bytes come from' if 'DO NOT MATCH THE HASHES' in ''.join(heard) else 'pip did not install what '+lock+' names, for the reason above. The head of that file says which platforms and versions of Python it is for'); code and sys.exit(code); code=0 if keep and not trees else subprocess.call([*cmd,'--no-index','--no-deps','--no-build-isolation','-r',req]); code and tell('a package of the checkout was not installed, for the reason above' if keep else lock+' does not hold everything '+req+' asks for. Run '+again+', which writes it again'); sys.exit(code or 10)" "import os,subprocess,sys,threading as t,urllib.request as r; from urllib.parse import urlsplit as u; prod,cmd,env,said=sys.argv[1],sys.argv[2:],dict(os.environ),[]; tell=lambda s: print(prod+': '+s,file=sys.stderr); raw=env.get('DELIVERY_NEXUS_URL','').strip(); t.excepthook=lambda a: said.append(a.exc_value); within=lambda f,s: (lambda w: (said.clear(),w.start(),w.join(s),(said or [None])[0])[3])(t.Thread(target=lambda: said.append(f()),daemon=True)); at=within(lambda: (lambda s: (s.scheme,s.hostname or '',s.port,s.path.rstrip('/')))(u(raw)),9) if raw else None; known='@' not in raw and isinstance(at,tuple) and at[0] in ('http','https') and at[1]; raw and not known and (tell('DELIVERY_NEXUS_URL is not an address like https://packages.example:8443 without a login; it is not shown here, because it may hold a password'),sys.exit(78)); scheme,host,port,path=at or ('','',None,''); base=scheme+'://'+('['+host+']' if ':' in host else host)+(':'+str(port) if port else '')+path; repo=base+'/repository/pypi/'; tls=scheme=='https'; want=bool(raw) and not env.get('PIP_INDEX_URL'); keep=lambda s,q,a: a if a.status//100 in (4,5) else r.HTTPErrorProcessor.https_response(s,q,a); web=r.build_opener(type('Q',(r.HTTPErrorProcessor,),{'https_response':keep})); ask=lambda: [(a.status,a.read(2000)) for p in ('simple/six/','packages/six/1.17.0/six-1.17.0-py2.py3-none-any.whl') for a in [web.open(repo+p,timeout=3)]][1]; got=within(ask,6) if want and tls else None; code,body=got if isinstance(got,tuple) else (None,b''); root=getattr(got,'reason',None) or got; why='pip needs HTTPS or hashes' if not tls else 'nobody has accepted its licence' if 'end user license agreement' in body.decode(errors='replace').lower() else 'HTTP '+str(code) if code else 'no answer within 6 s' if got is None else str(root) if isinstance(root,OSError) else type(got).__name__; good=want and tls and code==200; want and not good and tell(base+' gives no Python package ('+why+'), so pip loads from the internet'); ours=dict(env,PIP_INDEX_URL=repo+'simple'); ours.get('SSL_CERT_FILE') and ours.setdefault('PIP_CERT',ours['SSL_CERT_FILE']); heard=[]; hear=lambda p: ([(sys.stderr.write(l),heard.append(l)) for l in p.stderr],p.wait())[1]; good and (hear(subprocess.Popen(cmd,env=ours,stderr=subprocess.PIPE,text=True,errors='replace'))==0 and sys.exit(0),'--require-hashes' in cmd and 'DO NOT MATCH THE HASHES' in ''.join(heard) and (tell(base+' gives other bytes than the checkout names, so pip does not run again. See what that server holds; with DELIVERY_NEXUS_URL= in front the packages come from the internet'),sys.exit(1)), tell('pip failed with the packages of '+base+' (its own words are above). It runs once more, from the internet')); os.name=='nt' and sys.exit(subprocess.call(cmd,env=env)); os.execvpe(cmd[0],cmd,env)" "simplon" "%ORCH_IN_SRC%/requirements.txt" "%ORCH_IN_SRC%/requirements.lock" "%WRITES_LOCK%" /src/build/container/python pip install --user -q --disable-pip-version-check --root-user-action=ignore --no-warn-script-location || (
        if errorlevel 11 exit /b 1
        if not errorlevel 10 exit /b 1
        set "LAUNCH_HOW=.deps-hashed"
    )
    rem si#366: a simplon the install put over the image's own would run instead of it, silently.
    docker run %DOCKER_ARGS% %DOCKER_ENV% "%KERNEL_IMAGE%" python -I -c "import sys,sysconfig; from importlib import metadata as m; ub,req,pin,prod=sys.argv[1:5]; site=sysconfig.get_path('purelib','posix_user',{'userbase':ub}); found=[d for d in m.distributions(path=[site]) if (d.metadata['Name'] or '').lower()=='simplon']; own=m.version('simplon'); bad=[d.version for d in found if not d.version==own and not 'editable' in (d.read_text('direct_url.json') or '')]; bad and print(prod+': '+req+' pins simplon '+bad[0]+', and pip installed it over the simplon '+own+' the kernel image carries ('+pin+'), so every command would run '+bad[0]+' - make the simplon pin there and the image in that file agree, and run again.',file=sys.stderr); sys.exit(2 if bad else 0)" /src/build/container/python "src\python\orchestrator\requirements.txt" "deploy\image\image.pin" "simplon" || exit /b 2
    rem Before the stamp, which is what says that the install is good.
    >"%CDEPS%\.deps-image" echo %KERNEL_IMAGE%
    docker run %DOCKER_ARGS% %DOCKER_ENV% -e LAUNCH_HOW "%KERNEL_IMAGE%" python -c "import os,pathlib,sys; d=pathlib.Path(sys.argv[1]); h=d/os.environ['LAUNCH_HOW']; h.touch() if h.name=='.deps-stamp' else (d/'.installing.lock').replace(h)" /src/build/container/python || exit /b 1
)

docker run %DOCKER_ARGS% %DOCKER_ENV% %DOCKER_PASS% "%KERNEL_IMAGE%" python -u -m %LAUNCH_MODULE% %* & exit /b

:forward
rem The names this file sets on the container line itself, so a host value of them never crosses - the
rem same names the `.sh` launcher's skip arm lists, held equal by test_launch_container_env (si#479).
if /i "%~1"=="DELIVERY_ROUTE" goto :eof
if /i "%~1"=="DELIVERY_HOST_ROOT" goto :eof
if /i "%~1"=="DELIVERY_HOST_SYSTEM" goto :eof
if /i "%~1"=="DELIVERY_MOUNT_ROOT" goto :eof
if /i "%~1"=="DELIVERY_ENV_PASS" goto :eof
if /i "%~1"=="DELIVERY_FORWARDED" goto :eof
if /i "%~1"=="DELIVERY_DIST_CACHE" goto :eof
if /i "%~1"=="DELIVERY_DIR_CACHE" goto :eof
if /i "%~1"=="DELIVERY_DIR_CACHE_HOST" goto :eof
if /i "%~1"=="DELIVERY_ESTATES_MOUNT" goto :eof
if /i "%~1"=="DELIVERY_ESTATES_HOST" goto :eof
rem si#1135: the `.sh` launcher mounts this one at the container's ~/.docker; this file mounts nothing for it, so a
rem Windows container route pulls anonymously inside, as before - its host path means nothing in the container.
if /i "%~1"=="DELIVERY_REGISTRY_CONFIG" goto :eof
if /i "%~1"=="PYTHONPATH" goto :eof
if /i "%~1"=="PYTHONUSERBASE" goto :eof
if /i "%~1"=="HOME" goto :eof
rem A declared name is `:pass`'s, whichever namespace it is in: it reaches the kernel's process only (si#757).
for %%P in (%LAUNCH_ENV_PASS%) do if /i "%~1"=="%%P" goto :eof
if not defined %~1 goto :eof
set "DOCKER_ENV=%DOCKER_ENV% -e %~1"
goto :eof

:pass
rem A passed name the loader accepted: it never names what `:forward` skips (launcherenv refuses those).
if not defined %~1 goto :eof
set "DOCKER_PASS=%DOCKER_PASS% -e %~1"
goto :eof

:venv_route
where python >nul 2>&1
if errorlevel 1 (
    >&2 echo simplon: python is required ^(the orchestrator is host-Python^)
    exit /b 1
)

rem THE python THAT MAKES THE VENV IS THE FIRST ONE OUTSIDE IT (si#1430): an activated venv has its own first on PATH, and that
rem one goes with the venv. Where there is no other it still serves a venv that stays, and nothing is removed. Asked for
rem python.exe, since `where python` also names a file that cmd.exe does not run; without any, `python` is what cmd.exe finds.
set "HOST_PYTHON="
set "ONLY_OWN_PYTHON="
for /f "usebackq delims=" %%P in (`where python.exe 2^>nul`) do (
    if /i "%%~dpP"=="%VENV%\Scripts\" ( set "ONLY_OWN_PYTHON=1" ) else if not defined HOST_PYTHON set "HOST_PYTHON=%%P"
)
if defined HOST_PYTHON set "ONLY_OWN_PYTHON="
if not defined HOST_PYTHON set "HOST_PYTHON=python"

rem WITH A LOCK THE INSTALL STARTS FROM NO VENV (si#1403), so that what stands in it is what the lock names. Asked
rem first, as on the container route above: 10 keeps the venv, 0 makes room, all else ends the run and touches nothing.
if exist "%LOCK%" (
    "%HOST_PYTHON%" -c "import os,sys; j=os.path.join; t=os.path.getmtime; d,r,k=sys.argv[1:4]; v,h=j(d,'.deps-stamp'),j(d,'.deps-hashed'); l=os.path.isfile(k); s=h if l else v; sys.exit(0 if os.path.isfile(s) and t(s)>=t(r) and not (l and (os.path.isfile(v) or t(k)>t(s))) else 1)" "%VENV%" "%REQ%" "%LOCK%" || (
        set "LAUNCH_ROOM=1"
        "%HOST_PYTHON%" -I -c "import hashlib,os,signal,subprocess,sys; from pathlib import Path as P; signal.signal(2,signal.SIG_DFL); through,prod,req,lock,writes,place=sys.argv[1:7]; cmd=sys.argv[7:]; again='./'+prod+'.sh support launchers'; tell=lambda s: print(prod+': '+s,file=sys.stderr); there=os.path.isfile(lock); raw=P(lock).read_bytes() if there else b''; heard=[]; hear=lambda p: ([(sys.stderr.write(l),heard.append(l)) for l in p.stderr],p.wait())[1]; pip=lambda *a: hear(subprocess.Popen([sys.executable,'-I','-c',through,prod,*cmd,*a],stderr=subprocess.PIPE,text=True,errors='replace')); at=lambda p: os.path.normpath(os.path.join(os.path.dirname(lock),p)); own=lambda p: hashlib.sha256(chr(10).join(s for s in (l.strip() for l in P(p).read_text('utf-8','replace').splitlines()) if s and s[0] not in '#').encode()).hexdigest() if os.path.isfile(p) else ''; read=[l.split(None,3)[2:] for l in raw.decode('utf-8','replace').splitlines() if l.startswith('# read ')]; off=[at(p) for s,p in read if not own(at(p))==s] if read else [req]; there and off and not writes and (tell(lock+' was not written for '+off[0]+' as it is now, so nothing is installed. Run '+again+', which writes it again, look at what changed, and commit both'),sys.exit(1)); mark=lambda n: os.path.join(place,n); stamps=[n for n in map(mark,('.deps-stamp','.deps-hashed')) if os.path.isfile(n)]; keep=there and not off and stamps==[mark('.deps-hashed')] and P(stamps[0]).read_bytes()==raw; trees=[p for s,p in read if os.path.basename(p) in ('pyproject.toml','setup.py')]; keep and not cmd and (trees or os.utime(stamps[0]),sys.exit(10)); cmd or min(sys.version_info[:2],(3, 11))==(3, 11) or (tell(sys.executable+' is '+'.'.join(str(n) for n in sys.version_info[:2])+', and simplon needs Python 3.11 or newer, so no new environment is made and nothing was removed. Put a newer one first on PATH'),sys.exit(1)); cmd or sys.exit(0); keep or [os.remove(n) for n in stamps]; there or tell('there is no '+lock+', so pip installs by version and not by checksum. '+again+' writes it; commit it'); there and off and tell(lock+' was not written for '+off[0]+' as it is now, so this one command runs with packages installed by version, and writes it again'); there and not off or sys.exit(pip('-r',req)); P(mark('.installing.lock')).write_bytes(raw); code=0 if keep else pip('--require-hashes','-r',mark('.installing.lock')); code and not code==78 and tell('nothing was installed: a package named above has other bytes than '+lock+' says. Do not write that file again to get past it: find out first where those bytes come from' if 'DO NOT MATCH THE HASHES' in ''.join(heard) else 'pip did not install what '+lock+' names, for the reason above. The head of that file says which platforms and versions of Python it is for'); code and sys.exit(code); code=0 if keep and not trees else subprocess.call([*cmd,'--no-index','--no-deps','--no-build-isolation','-r',req]); code and tell('a package of the checkout was not installed, for the reason above' if keep else lock+' does not hold everything '+req+' asks for. Run '+again+', which writes it again'); sys.exit(code or 10)" "" "simplon" "%REQ%" "%LOCK%" "%WRITES_LOCK%" "%VENV%" || (
            if errorlevel 11 exit /b 1
            if not errorlevel 10 exit /b 1
            set "LAUNCH_ROOM="
        )
        if defined LAUNCH_ROOM (
            if defined ONLY_OWN_PYTHON (
                >&2 echo simplon: %VENV% has to be made again, and the only python on PATH is the one in it, so nothing was removed.
                >&2 echo simplon: Put the python of this machine on PATH and run again.
                exit /b 1
            )
            del /q "%VENV%\.deps-hashed" 2>nul
            if exist "%VENV%" rmdir /s /q "%VENV%"
            if exist "%VENV%" (
                >&2 echo simplon: %VENV% cannot be removed whole: a file in it may be in use. Close what uses it and run again.
                exit /b 1
            )
        )
    )
)

rem Create the venv on first use, and REBUILD it when it is broken. The first gate is
rem pip, not the directory: an interrupted first run leaves a venv that has python.exe
rem and no pip.exe, and a check on the directory would call that healthy and then fail
rem on the install below, every run, forever. That case is rebuilt without a word.
rem
rem A venv WITH pip.exe can still be broken (si#847, the Windows half of si#844): when its
rem base Python is uninstalled or moved, Scripts\python.exe and Scripts\pip.exe stay, and
rem the run fails later about something else. Nothing readable on disk says so - the
rem interpreter is embedded in pip.exe, and python.exe finds it through pyvenv.cfg - so
rem the host python asks the venv's own python, with a time limit, to import pip and name
rem its prefix (`simplon.cli.bootstrap.VENV_CHECK`). It answers 0 whole, 3 broken (the
rem one case rebuilt, once), or anything else: no verdict, and a venv that may only be
rem slow is not thrown away on a guess. `if errorlevel N` means N OR MORE, so the order
rem of the four lines after it is the meaning.
rem
rem `rmdir` first so nothing half-built survives the rebuild - that takes the stamp with
rem it, which is what forces the fresh dependency install afterwards.
set "VENV_CHECK_SECONDS=120"
if not exist "%VPIP%" goto :venv_build
"%HOST_PYTHON%" -c "import os,subprocess,sys,threading; venv,py,prod,secs=sys.argv[1:5]; say=lambda what,rc: sys.exit(print(prod+': the venv at '+venv+' '+what,file=sys.stderr) or rc); os.path.isfile(py) or say('has no python at '+py,3); p=subprocess.Popen([py,'-c','import sys,pip; print(sys.prefix)'],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True); t=threading.Timer(float(secs),p.kill); t.start(); out,err=p.communicate(); late=not t.is_alive(); t.cancel(); late and say('did not answer within '+secs+' s when its python was started; it is left as it is',2); p.returncode and say('has a python that does not run with pip ('+([l.strip() for l in err.splitlines() if l.strip()] or ['exit code '+str(p.returncode)])[-1]+')',3); here=out.strip(); os.path.isdir(here) and os.path.samefile(here,venv) or say('has a python that runs as '+(here or 'nothing')+', not as this venv',3)" "%VENV%" "%VPY%" "simplon" %VENV_CHECK_SECONDS%
if errorlevel 4 goto :venv_undecided
if errorlevel 3 goto :venv_broken
if errorlevel 1 goto :venv_undecided
goto :venv_ready

:venv_undecided
>&2 echo simplon: could not tell whether the venv at %VENV% is whole ^(above^), so it is
>&2 echo simplon: left as it is. To rebuild it, remove that directory by hand and run again.
exit /b 1

:venv_broken
>&2 echo simplon: rebuilding %VENV%

:venv_build
if defined ONLY_OWN_PYTHON (
    >&2 echo simplon: %VENV% has to be made again, and the only python on PATH is the one in it, so nothing was removed.
    >&2 echo simplon: Put the python of this machine on PATH and run again.
    exit /b 1
)
del /q "%VENV%\.deps-hashed" 2>nul
if exist "%VENV%" rmdir /s /q "%VENV%"
if exist "%VENV%" (
    >&2 echo simplon: %VENV% cannot be removed whole: a file in it may be in use. Close what uses it and run again.
    exit /b 1
)
"%HOST_PYTHON%" -m venv "%VENV%"
if not exist "%VPIP%" (
    >&2 echo simplon: could not provision pip into %VENV%. Check that this Python
    >&2 echo simplon: has venv support: python -m ensurepip --version
    exit /b 1
)
rem ONE REBUILD. A venv that comes back broken is not rebuilt again: the python that built it is
rem what builds it broken, and the way out is named instead of looping.
"%HOST_PYTHON%" -c "import os,subprocess,sys,threading; venv,py,prod,secs=sys.argv[1:5]; say=lambda what,rc: sys.exit(print(prod+': the venv at '+venv+' '+what,file=sys.stderr) or rc); os.path.isfile(py) or say('has no python at '+py,3); p=subprocess.Popen([py,'-c','import sys,pip; print(sys.prefix)'],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True); t=threading.Timer(float(secs),p.kill); t.start(); out,err=p.communicate(); late=not t.is_alive(); t.cancel(); late and say('did not answer within '+secs+' s when its python was started; it is left as it is',2); p.returncode and say('has a python that does not run with pip ('+([l.strip() for l in err.splitlines() if l.strip()] or ['exit code '+str(p.returncode)])[-1]+')',3); here=out.strip(); os.path.isdir(here) and os.path.samefile(here,venv) or say('has a python that runs as '+(here or 'nothing')+', not as this venv',3)" "%VENV%" "%VPY%" "simplon" %VENV_CHECK_SECONDS%
if errorlevel 1 (
    >&2 echo simplon: the venv at %VENV% is still not whole after rebuilding it ^(above^).
    >&2 echo simplon: Remove %VENV% by hand and run again; it is rebuilt from scratch by the
    >&2 echo simplon: first python on PATH. If it comes back the same, that python is what builds it.
    exit /b 1
)

:venv_ready
rem cmd.exe cannot compare file times; Python can. The install runs under the python the check
rem above asked, not pip.exe: pip.exe names its interpreter inside the binary, which nothing here
rem reads, and a venv copied with its checkout keeps naming the original's - whose site-packages the
rem install would then go into.
rem It goes through the network's package server when DELIVERY_NEXUS_URL names one that gives a file (si#1053).
rem Due, too, when the lock is newer, or is there and something came in by version (si#1403).
"%HOST_PYTHON%" -c "import os,sys; j=os.path.join; t=os.path.getmtime; d,r,k=sys.argv[1:4]; v,h=j(d,'.deps-stamp'),j(d,'.deps-hashed'); l=os.path.isfile(k); s=h if l else v; sys.exit(0 if os.path.isfile(s) and t(s)>=t(r) and not (l and (os.path.isfile(v) or t(k)>t(s))) else 1)" "%VENV%" "%REQ%" "%LOCK%" || (
    rem Set before the install: in a .cmd file `set` itself puts ERRORLEVEL back to 0.
    set "LAUNCH_HOW=.deps-stamp"
    rem si#757: without the declared names, which reach the kernel's process only, as in the container.
    setlocal
    for %%N in (%LAUNCH_ENV_PASS%) do set "%%N="
    "%HOST_PYTHON%" -I -c "import hashlib,os,signal,subprocess,sys; from pathlib import Path as P; signal.signal(2,signal.SIG_DFL); through,prod,req,lock,writes,place=sys.argv[1:7]; cmd=sys.argv[7:]; again='./'+prod+'.sh support launchers'; tell=lambda s: print(prod+': '+s,file=sys.stderr); there=os.path.isfile(lock); raw=P(lock).read_bytes() if there else b''; heard=[]; hear=lambda p: ([(sys.stderr.write(l),heard.append(l)) for l in p.stderr],p.wait())[1]; pip=lambda *a: hear(subprocess.Popen([sys.executable,'-I','-c',through,prod,*cmd,*a],stderr=subprocess.PIPE,text=True,errors='replace')); at=lambda p: os.path.normpath(os.path.join(os.path.dirname(lock),p)); own=lambda p: hashlib.sha256(chr(10).join(s for s in (l.strip() for l in P(p).read_text('utf-8','replace').splitlines()) if s and s[0] not in '#').encode()).hexdigest() if os.path.isfile(p) else ''; read=[l.split(None,3)[2:] for l in raw.decode('utf-8','replace').splitlines() if l.startswith('# read ')]; off=[at(p) for s,p in read if not own(at(p))==s] if read else [req]; there and off and not writes and (tell(lock+' was not written for '+off[0]+' as it is now, so nothing is installed. Run '+again+', which writes it again, look at what changed, and commit both'),sys.exit(1)); mark=lambda n: os.path.join(place,n); stamps=[n for n in map(mark,('.deps-stamp','.deps-hashed')) if os.path.isfile(n)]; keep=there and not off and stamps==[mark('.deps-hashed')] and P(stamps[0]).read_bytes()==raw; trees=[p for s,p in read if os.path.basename(p) in ('pyproject.toml','setup.py')]; keep and not cmd and (trees or os.utime(stamps[0]),sys.exit(10)); cmd or min(sys.version_info[:2],(3, 11))==(3, 11) or (tell(sys.executable+' is '+'.'.join(str(n) for n in sys.version_info[:2])+', and simplon needs Python 3.11 or newer, so no new environment is made and nothing was removed. Put a newer one first on PATH'),sys.exit(1)); cmd or sys.exit(0); keep or [os.remove(n) for n in stamps]; there or tell('there is no '+lock+', so pip installs by version and not by checksum. '+again+' writes it; commit it'); there and off and tell(lock+' was not written for '+off[0]+' as it is now, so this one command runs with packages installed by version, and writes it again'); there and not off or sys.exit(pip('-r',req)); P(mark('.installing.lock')).write_bytes(raw); code=0 if keep else pip('--require-hashes','-r',mark('.installing.lock')); code and not code==78 and tell('nothing was installed: a package named above has other bytes than '+lock+' says. Do not write that file again to get past it: find out first where those bytes come from' if 'DO NOT MATCH THE HASHES' in ''.join(heard) else 'pip did not install what '+lock+' names, for the reason above. The head of that file says which platforms and versions of Python it is for'); code and sys.exit(code); code=0 if keep and not trees else subprocess.call([*cmd,'--no-index','--no-deps','--no-build-isolation','-r',req]); code and tell('a package of the checkout was not installed, for the reason above' if keep else lock+' does not hold everything '+req+' asks for. Run '+again+', which writes it again'); sys.exit(code or 10)" "import os,subprocess,sys,threading as t,urllib.request as r; from urllib.parse import urlsplit as u; prod,cmd,env,said=sys.argv[1],sys.argv[2:],dict(os.environ),[]; tell=lambda s: print(prod+': '+s,file=sys.stderr); raw=env.get('DELIVERY_NEXUS_URL','').strip(); t.excepthook=lambda a: said.append(a.exc_value); within=lambda f,s: (lambda w: (said.clear(),w.start(),w.join(s),(said or [None])[0])[3])(t.Thread(target=lambda: said.append(f()),daemon=True)); at=within(lambda: (lambda s: (s.scheme,s.hostname or '',s.port,s.path.rstrip('/')))(u(raw)),9) if raw else None; known='@' not in raw and isinstance(at,tuple) and at[0] in ('http','https') and at[1]; raw and not known and (tell('DELIVERY_NEXUS_URL is not an address like https://packages.example:8443 without a login; it is not shown here, because it may hold a password'),sys.exit(78)); scheme,host,port,path=at or ('','',None,''); base=scheme+'://'+('['+host+']' if ':' in host else host)+(':'+str(port) if port else '')+path; repo=base+'/repository/pypi/'; tls=scheme=='https'; want=bool(raw) and not env.get('PIP_INDEX_URL'); keep=lambda s,q,a: a if a.status//100 in (4,5) else r.HTTPErrorProcessor.https_response(s,q,a); web=r.build_opener(type('Q',(r.HTTPErrorProcessor,),{'https_response':keep})); ask=lambda: [(a.status,a.read(2000)) for p in ('simple/six/','packages/six/1.17.0/six-1.17.0-py2.py3-none-any.whl') for a in [web.open(repo+p,timeout=3)]][1]; got=within(ask,6) if want and tls else None; code,body=got if isinstance(got,tuple) else (None,b''); root=getattr(got,'reason',None) or got; why='pip needs HTTPS or hashes' if not tls else 'nobody has accepted its licence' if 'end user license agreement' in body.decode(errors='replace').lower() else 'HTTP '+str(code) if code else 'no answer within 6 s' if got is None else str(root) if isinstance(root,OSError) else type(got).__name__; good=want and tls and code==200; want and not good and tell(base+' gives no Python package ('+why+'), so pip loads from the internet'); ours=dict(env,PIP_INDEX_URL=repo+'simple'); ours.get('SSL_CERT_FILE') and ours.setdefault('PIP_CERT',ours['SSL_CERT_FILE']); heard=[]; hear=lambda p: ([(sys.stderr.write(l),heard.append(l)) for l in p.stderr],p.wait())[1]; good and (hear(subprocess.Popen(cmd,env=ours,stderr=subprocess.PIPE,text=True,errors='replace'))==0 and sys.exit(0),'--require-hashes' in cmd and 'DO NOT MATCH THE HASHES' in ''.join(heard) and (tell(base+' gives other bytes than the checkout names, so pip does not run again. See what that server holds; with DELIVERY_NEXUS_URL= in front the packages come from the internet'),sys.exit(1)), tell('pip failed with the packages of '+base+' (its own words are above). It runs once more, from the internet')); os.name=='nt' and sys.exit(subprocess.call(cmd,env=env)); os.execvpe(cmd[0],cmd,env)" "simplon" "%REQ%" "%LOCK%" "%WRITES_LOCK%" "%VENV%" "%VPY%" -m pip install -q --disable-pip-version-check || (
        if errorlevel 11 exit /b 1
        if not errorlevel 10 exit /b 1
        set "LAUNCH_HOW=.deps-hashed"
    )
    "%HOST_PYTHON%" -c "import os,pathlib,sys; d=pathlib.Path(sys.argv[1]); h=d/os.environ['LAUNCH_HOW']; h.touch() if h.name=='.deps-stamp' else (d/'.installing.lock').replace(h)" "%VENV%" || exit /b 1
    endlocal
)

set "PYTHONPATH=%LAUNCH_ORCH_DIR%;%PYTHONPATH%"
"%VPY%" -u -m %LAUNCH_MODULE% %* & exit /b

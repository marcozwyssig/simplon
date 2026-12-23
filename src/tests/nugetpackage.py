"""A NuGet package built in memory, for the tests of `release:nuget` and `test:nuget` (si#1315): the parts a pack writes
anew each time (the core properties file's random name, the relation file naming it, the zip times) are arguments."""
import io
import zipfile


def nupkg(id_="Core", version="1.4.0", dll=b"dll", *, core="a1", when=(2026, 1, 1, 0, 0, 0), dependencies=(), extra=(),
          creator="me", types="") -> bytes:
    """The bytes of `<id_>.<version>.nupkg` with one assembly, or none where `dll` is None.
    `types` is the nuspec's `<packageTypes>` element."""
    wanted = "".join(f'<dependency id="{each}" version="1.0.0" />' for each in dependencies)
    nuspec = (f'<package xmlns="http://schemas.microsoft.com/packaging/2013/05/nuspec.xsd"><metadata><id>{id_}</id>'
              f'<version>{version}</version><authors>a</authors><description>d</description>'
              f'{types}<dependencies><group targetFramework="net9.0">{wanted}</group></dependencies></metadata></package>')
    properties = f"package/services/metadata/core-properties/{core}.psmdcp"
    entries = [("_rels/.rels", f'<r Target="/{properties}"/>'.encode()), (f"{id_}.nuspec", nuspec.encode()),
               *([(f"lib/net9.0/{id_}.dll", dll)] if dll is not None else []),
               ("[Content_Types].xml", f"<Types {core}/>".encode()), (properties, creator.encode()), *extra]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in entries:
            archive.writestr(zipfile.ZipInfo(name, when), data)
    return out.getvalue()

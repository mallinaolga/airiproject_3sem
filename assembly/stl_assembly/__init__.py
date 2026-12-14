"""Reference-guided, mesh-only assembly from STL files."""
from .geometry import Settings


def assemble(reference,parts,output,settings=None,**kwargs):
    from .workflow import assemble as run
    return run(reference,parts,output,settings or Settings(),**kwargs)


def assemble_with_extras(reference, parts, output, settings=None, **kwargs):
    """Select the STL parts needed to reproduce the reference."""
    return assemble(reference, parts, output, settings, allow_extras=True, **kwargs)


__all__=['Settings','assemble','assemble_with_extras']

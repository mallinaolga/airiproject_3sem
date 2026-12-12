"""Reference-guided, mesh-only assembly from STL files."""
from .geometry import Settings


def assemble(reference,parts,output,settings=None,**kwargs):
    from .workflow import assemble as run
    return run(reference,parts,output,settings or Settings(),**kwargs)


__all__=['Settings','assemble']

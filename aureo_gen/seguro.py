"""
Código que escribe la IA para una pieza especial (decisión 038 de Jarvis): se revisa ANTES de correrlo.

La IA puede escribir el cuerpo de `def construir(c):` para una pieza que el constructor general no sabe hacer (una
moldura, un escurridor, un respaldo de listones curvos). Ese texto viene de un modelo que miró una foto, así que se trata
como no confiable:
  - solo se acepta un subconjunto de Python (sin import, sin atributos que empiecen con «_», sin open/eval/exec/getattr…);
  - corre dentro de Blender sin las claves (el constructor se lanza con un entorno limpio) y con un tope de tiempo;
  - solo ve `c`: la caja de la pieza, sus materiales y las herramientas de geometría (caja, varilla, tubo, cubeta,
    cilindro, unir, restar), más math y Vector.
Solo biblioteca estándar: lo importa también el constructor, que corre con el Python de Blender.
"""
import ast

MAX_LARGO = 8000
PROHIBIDOS = {
    "open", "exec", "eval", "compile", "__import__", "globals", "locals", "vars", "getattr", "setattr", "delattr", "input",
    "breakpoint", "help", "exit", "quit", "memoryview", "type", "object", "super", "classmethod", "staticmethod", "property",
    "dir", "id", "hash", "bytes", "bytearray", "issubclass", "isinstance", "callable", "format", "repr", "print", "iter", "next",
}
ATRIBUTOS_PROHIBIDOS = {"gi_frame", "gi_code", "f_globals", "f_locals", "f_back", "tb_frame", "co_code", "func_globals",
                        "mro", "format_map", "load", "driver_namespace", "app", "ops", "utils", "path", "context", "data",
                        "filepath", "texts", "handlers", "script_paths", "user_resource"}
NODOS = (
    ast.Module, ast.FunctionDef, ast.arguments, ast.arg, ast.Return, ast.Assign, ast.AugAssign, ast.AnnAssign, ast.For,
    ast.While, ast.If, ast.Expr, ast.Pass, ast.Break, ast.Continue, ast.BoolOp, ast.BinOp, ast.UnaryOp, ast.Compare,
    ast.Call, ast.keyword, ast.IfExp, ast.Constant, ast.Name, ast.Load, ast.Store, ast.Del, ast.Attribute, ast.Subscript,
    ast.Slice, ast.List, ast.Tuple, ast.Dict, ast.Set, ast.ListComp, ast.GeneratorExp, ast.DictComp, ast.comprehension,
    ast.And, ast.Or, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.USub, ast.UAdd, ast.Not,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn, ast.Is, ast.IsNot, ast.Lambda, ast.Starred,
)
PERMITIDOS = {"range": range, "len": len, "min": min, "max": max, "abs": abs, "round": round, "float": float, "int": int,
              "list": list, "tuple": tuple, "enumerate": enumerate, "zip": zip, "sum": sum, "dict": dict, "bool": bool,
              "sorted": sorted, "reversed": reversed, "any": any, "all": all, "True": True, "False": False, "None": None}


def revisar(codigo):
    """'' si el código se puede correr; si no, el motivo."""
    codigo = str(codigo or "")
    if not codigo.strip():
        return "vacío"
    if len(codigo) > MAX_LARGO:
        return "demasiado largo"
    try:
        arbol = ast.parse("def construir(c):\n" + "\n".join("    " + l for l in codigo.splitlines()))
    except SyntaxError as e:
        return f"no es Python válido ({e.msg}, línea {max(1, (e.lineno or 2) - 1)})"
    for n in ast.walk(arbol):
        if not isinstance(n, NODOS):
            return f"usa algo no permitido ({type(n).__name__})"
        if isinstance(n, ast.Name) and (n.id in PROHIBIDOS or n.id.startswith("_")):
            return f"usa «{n.id}»"
        if isinstance(n, ast.Attribute) and (n.attr.startswith("_") or n.attr in ATRIBUTOS_PROHIBIDOS):
            return f"usa «.{n.attr}»"
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and ("__" in n.value or len(n.value) > 200):
            return "usa un texto no permitido"
        if isinstance(n, ast.FunctionDef) and n.name != "construir":
            return "define otra función (usa lambda o escribe todo en el cuerpo)"
    return ""


def compilar(codigo):
    """La función construir(c) lista para llamar, en un espacio sin nada más que lo permitido."""
    motivo = revisar(codigo)
    if motivo:
        raise ValueError(f"código de la pieza rechazado: {motivo}")
    fuente = "def construir(c):\n" + "\n".join("    " + l for l in str(codigo).splitlines())
    espacio = {"__builtins__": dict(PERMITIDOS)}
    exec(compile(fuente, "<pieza>", "exec"), espacio)  # noqa: S102 — revisado arriba, sin builtins peligrosos
    return espacio["construir"]

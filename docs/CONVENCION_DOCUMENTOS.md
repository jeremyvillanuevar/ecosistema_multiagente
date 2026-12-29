---
tipo: norma
estado: vigente
fecha: 2026-12-14
tema: Convencion de fichas e indice de documentos
resumen: Todo .md rastreado lleva ficha YAML; INDICE.md se genera con gen_indice_docs; exclusiones con motivo.
---

# Convención de documentos (fichas e índice)

Un `.md` que nadie registra es, para los agentes, como si no existiera. Por eso **todo
`.md` rastreado por git** lleva una **ficha** y el índice `INDICE.md` (raíz) lo lista.

## 1. La ficha

Bloque YAML simple en la **primera línea** del archivo, delimitado por `---`. Solo líneas
`clave: valor` en una línea (sin anidados, sin listas, sin comillas obligatorias). UTF-8 y LF.

```
---
tipo: referencia
estado: vigente
fecha: 2026-12-14
tema: texto corto (<= 60 caracteres)
resumen: una línea (<= 200 caracteres)
---
```

Campos:

- `tipo` (obligatorio): uno de `norma`, `referencia`, `bitacora`, `auditoria`, `encargo`, `propuesta`.
- `estado` (obligatorio): uno de `vigente`, `historico`, `reemplazado`.
- `reemplazado_por` (opcional): ruta relativa a otro `.md` rastreado que exista; **obligatorio** si `estado: reemplazado`.
- `fecha` (obligatorio): `YYYY-MM-DD` válida.
- `tema` (obligatorio): no vacío, <= 60 caracteres.
- `resumen` (obligatorio): no vacío, una línea, <= 200 caracteres.

Las claves desconocidas se **permiten** (se ignoran): así la ficha puede convivir con el
frontmatter de otra herramienta.

## 2. El índice

`INDICE.md` (raíz) es **generado**; nunca se edita a mano. Agrupa por estado (vigente,
luego historico, luego reemplazado) y, dentro, por tipo; enlaza cada documento con su tema
y resumen. Para regenerarlo:

```
python -m src.core.gen_indice_docs
python -m src.core.gen_indice_docs --check   # no escribe; rc 1 si falta una ficha o el índice está viejo
```

El `--check` corre en el CI, en `scripts/push_rama_pc.ps1` y en `scripts/sincronizar_pc.ps1 -Cierre`: si falla, no se publica.

## 3. Exclusión

Una **exclusión** es una entrada de `EXCLUSIONES` en `src/core/gen_indice_docs.py`
(ruta → motivo). Se usa solo cuando la ficha rompería algo: archivos **generados** por
código, **prompts** que se envían a un modelo, documentos que una **prueba lee como texto**
o que exigen un frontmatter propio. Los excluidos se listan igual en el índice, con su motivo.

## 4. Regla

Todo `.md` nuevo lleva ficha y se corre `python -m src.core.gen_indice_docs` antes del
commit. `--check` lo exige el CI y el push. Ante la duda, excluye con motivo y anótalo.

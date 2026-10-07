# Language Settings and Translations

## Change the GUI language

Open **Settings** in the top toolbar, choose a language under **Language**, then click **Save**.

Choose **English**, **中文（简体）** (Mandarin, simplified Chinese), **Español** or **Deutsch** under Language and save to apply the GUI language immediately. The preference is retained across launches. Translation catalogs are UTF-8 JSON files in `resource/localization` (`en.json`, `zh_CN.json`, `es.json`, `de.json`). Each English source template maps to its translated text; retain named placeholders such as `{p0}`, HTML markup and file extensions when editing a translation. KiCad property keys, electrical pin types, units and component data retain their original stored values.

## Edit or add translated text

Edit the appropriate catalog: [English](../resource/localization/en.json), [simplified Chinese](../resource/localization/zh_CN.json), [Spanish](../resource/localization/es.json) or [German](../resource/localization/de.json).

Each key is the exact English source text used by the application; its value is the translation. For example, the German catalog contains entries such as:

```json
{
  "Save Changes": "Änderungen speichern",
  "Part found: {p0}": "Bauteil gefunden: {p0}"
}
```

- To correct a translation, change its value and keep the English key unchanged.
- To add a new GUI message, use `tr("English source text")` in the Python code and add that exact key to **every** catalog, including `en.json`. The English value should match the source text.
- Preserve named placeholders (`{p0}`, `{p1}`), Qt placeholders (`%1`, `%2`), HTML tags, file extensions and JSON escapes such as `\n`. Keep values nonempty and save the files as UTF-8.

Missing keys fall back to English at runtime, but the localization checks require all catalogs to contain the same keys. Restart the application after editing a catalog because catalogs are cached in memory.

## Add a language

1. Copy `resource/localization/en.json` to a new catalog, for example `resource/localization/fr.json`, and translate the values while keeping all keys.
2. Register the language in `LANGUAGES` in [src/localization.py](../src/localization.py). For French, add this entry to the dictionary:

   ```python
   "French": ("fr", "Français"),
   ```

   The dictionary key is the stored settings identifier, the first tuple value determines the catalog filename and Qt locale, and the second is the label shown in Settings. The language dropdown and settings validation use this dictionary automatically.
3. Restart the application, select the new language in **Settings**, and check the tabs and dialogs. Rebuild packaged executables to include the updated code and catalogs.

Standard Qt controls also use the application catalogs. You can optionally provide `resource/localization/qtbase_<locale>.qm` for additional Qt translations; keep the applicable license notices with those files.

The `qtbase_de.qm` and `qtbase_es.qm` files provide additional standard Qt dialog translations from Qt 5.15.2, as distributed with PyQt5-Qt5. Their license notices are in `resource/localization/LICENSE.qt`. Application catalogs also translate standard Qt controls, including simplified Chinese.

## Check translation changes

After [setup](../README.md#setup-and-run), run the localization checks with the project's Python environment:

```bash
python -m unittest discover -s src/tests -p test_localization.py -v
```

These checks verify catalog coverage, matching placeholders and HTML tags, language persistence, and translated GUI controls.

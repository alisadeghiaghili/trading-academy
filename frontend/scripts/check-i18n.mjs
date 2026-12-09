#!/usr/bin/env node
/**
 * i18n key-parity check.
 *
 * 1. Extracts every literal t("key") / t('key') reference from frontend/src.
 * 2. Flattens each locale JSON (en, fa, de) into dot-keys.
 * 3. Reports:
 *    - keys referenced in code but missing from a locale,
 *    - keys present in one locale but not in the others (3-way parity).
 *
 * Dynamic keys (t(`ns.${x}`)) cannot be checked statically and are ignored.
 * Exits 1 when any problem is found. Run via: npm run i18n:check
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const root = join(__dirname, "..");
const srcDir = join(root, "src");
const localeDir = join(srcDir, "i18n", "locales");
const LOCALES = ["en", "fa", "de"];

function walk(dir) {
  const out = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) out.push(...walk(full));
    else if (/\.(ts|tsx)$/.test(entry)) out.push(full);
  }
  return out;
}

function flatten(obj, prefix = "") {
  const keys = [];
  for (const [k, v] of Object.entries(obj)) {
    const path = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === "object") keys.push(...flatten(v, path));
    else keys.push(path);
  }
  return keys;
}

// Literal t("key") / t('key') — dynamic template literals are skipped.
const T_RE = /(^|[^A-Za-z0-9_$])t\(\s*(["'])([^"'\n]+)\2/g;

const referenced = new Map(); // key -> Set of files
for (const file of walk(srcDir)) {
  const text = readFileSync(file, "utf8");
  let m;
  T_RE.lastIndex = 0;
  while ((m = T_RE.exec(text)) !== null) {
    const key = m[3];
    if (!referenced.has(key)) referenced.set(key, new Set());
    referenced.get(key).add(file.replace(root, "").replace(/\\/g, "/"));
  }
}

const locales = {};
for (const loc of LOCALES) {
  const json = JSON.parse(readFileSync(join(localeDir, `${loc}.json`), "utf8"));
  locales[loc] = new Set(flatten(json));
}

let failed = false;
const fail = (msg) => {
  console.error(msg);
  failed = true;
};

// 1. Referenced-but-missing keys per locale.
for (const loc of LOCALES) {
  const missing = [...referenced.keys()].filter((k) => !locales[loc].has(k)).sort();
  if (missing.length) {
    fail(`\n[${loc}] missing ${missing.length} referenced key(s):`);
    for (const k of missing) {
      fail(`  ${k}  <- ${[...referenced.get(k)].join(", ")}`);
    }
  }
}

// 2. Three-way parity.
const allKeys = new Set([...locales.en, ...locales.fa, ...locales.de]);
for (const key of [...allKeys].sort()) {
  const present = LOCALES.filter((l) => locales[l].has(key));
  if (present.length !== LOCALES.length) {
    fail(`\nparity: "${key}" present in [${present.join(", ")}], missing in [${LOCALES.filter((l) => !locales[l].has(key)).join(", ")}]`);
  }
}

// 3. Summary.
const counts = LOCALES.map((l) => `${l}: ${locales[l].size}`).join(", ");
if (!failed) {
  console.log(`OK — ${referenced.size} referenced keys, all present in every locale. Parity: ${counts}.`);
} else {
  console.error("\ni18n check FAILED.");
  process.exit(1);
}
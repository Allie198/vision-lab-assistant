// The old platform's text helpers, Turkish only: the English text is the key, a missing entry stays English.
import { createElement, Fragment, isValidElement, type ReactNode } from "react";

import { SERVER } from "./server";
import { tr as TURKISH } from "./tr";

type Value = string | number | boolean | null | undefined;
export type Params = Record<string, Value>;

export const locale = (): string => "tr-TR";
export const lower = (s: string): string => s.toLocaleLowerCase(locale());

const find = (key: string) => (Object.prototype.hasOwnProperty.call(TURKISH, key) ? TURKISH[key] : key);
const show = (v: Value) => (v === null || v === undefined || typeof v === "boolean" ? "" : String(v));

export function t(key: string, params?: Params): string {
  if (!key) return key;
  return find(key).replace(/\{\{|\}\}|\{(\w+)\}/g, (m, name?: string) => (name === undefined ? m[0] : params && name in params ? show(params[name]) : m));
}

/** Turkish nouns stay singular after a number, so the second text serves both unless the first has its own entry. */
export function tn(one: string, many: string, n: number, params?: Params): string {
  return t(n === 1 && Object.prototype.hasOwnProperty.call(TURKISH, one) ? one : many, { n, ...params });
}

export function rich(key: string, params: Record<string, ReactNode>): ReactNode {
  return find(key).split(/(\{\{|\}\}|\{\w+\})/).map((part, i) => {
    if (part === "{{" || part === "}}") return part[0];
    const name = /^\{(\w+)\}$/.exec(part)?.[1];
    const v = name !== undefined && name in params ? params[name] : part;
    return isValidElement(v) ? createElement(Fragment, { key: i }, v) : typeof v === "boolean" ? null : v;
  });
}

/** Marks a text defined outside a component; it is translated where it is shown. */
export const msg = (text: string): string => text;

/** A message from the monitoring service: known ones in Turkish, others as they came. */
export function serverText(text: string | null | undefined): string {
  if (!text) return "";
  if (Object.prototype.hasOwnProperty.call(SERVER, text)) return SERVER[text];
  for (const [re, names, say] of patterns()) {
    const got = re.exec(text);
    if (got) return say.replace(/\{(\w+)\}/g, (_, n: string) => got[names.indexOf(n) + 1] ?? "");
  }
  return text;
}

let compiled: [RegExp, string[], string][] | null = null;
function patterns() {
  return compiled ??= Object.entries(SERVER).filter(([en]) => /\{\w+\}/.test(en)).map(([en, say]) => {
    const parts = en.split(/\{(\w+)\}/);
    const re = parts.map((p, i) => (i % 2 ? "([\\s\\S]+?)" : p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))).join("");
    return [new RegExp(`^${re}$`), parts.filter((_, i) => i % 2), say];
  });
}

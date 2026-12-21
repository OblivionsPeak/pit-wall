/* Tiny element builder. Text always goes in as text, never as HTML. */
export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false || k === "value") continue;
    if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "class") node.className = v;
    else if (k === "style") for (const [name, x] of Object.entries(v)) node.style.setProperty(name, x);
    else node.setAttribute(k, v === true ? "" : v);
  }
  node.append(...children.flat().filter(c => c != null && c !== false));
  if (props.value != null) node.value = props.value;   // a select needs its options first
  return node;
}

/** A labelled text box. `onValue` gets the raw text on every keystroke. */
export function field(label, value, onValue, { class: wide = "", ...props } = {}) {
  return el("label", { class: `field ${wide}` }, el("span", {}, label),
    el("input", { type: "text", autocomplete: "off", value, ...props, oninput: e => onValue(e.target.value) }));
}

export function choice(label, value, options, onValue) {
  return el("label", { class: "field" }, el("span", {}, label),
    el("select", { value, "aria-label": label, onchange: e => onValue(e.target.value) }, options.map(([v, text]) => el("option", { value: v }, text))));
}

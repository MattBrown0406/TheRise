// Shared isolated browser stubs for app tests and the source monitor.
export function headlessApp() {
  function makeElement(id = "") {
    const element = {
      id,
      dataset: {},
      style: {},
      classList: {
        _set: new Set(),
        add(name) { this._set.add(name); },
        remove(name) { this._set.delete(name); },
        toggle(name, force) { force ? this._set.add(name) : this._set.delete(name); },
        contains(name) { return this._set.has(name); }
      },
      innerHTML: "",
      children: [],
      addEventListener() {},
      removeEventListener() {},
      setAttribute() {},
      getAttribute() { return null; },
      appendChild() {},
      removeChild() {},
      scrollIntoView() {},
      click() {},
      scrollTop: 0,
      // Nothing here has a layout, so every box is at the origin. Enough for the
      // scroll helpers to run; where a scroll position actually matters it is
      // measured in real Chromium by scripts/test-app-dom.mjs.
      getBoundingClientRect() { return { top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0 }; },
      querySelector() { return null; },
      querySelectorAll() { return []; },
      getContext() { return null; }
    };
    return element;
  }

  const elements = new Map();
  function elementFor(key) {
    if (!elements.has(key)) elements.set(key, makeElement(String(key).replace(/^#/, "")));
    return elements.get(key);
  }

  // The single active screen, so activeScreenId() has something to find.
  const activeView = makeElement("today");
  activeView.classList.add("active");

  const document = {
    querySelector(selector) {
      if (selector === ".view.active") return activeView;
      return elementFor(selector);
    },
    querySelectorAll() { return []; },
    createElement(tag) { return makeElement(tag); },
    addEventListener() {},
    body: makeElement("body"),
    documentElement: makeElement("html")
  };

  const storage = new Map();
  const localStorage = {
    getItem(key) { return storage.has(key) ? storage.get(key) : null; },
    setItem(key, value) { storage.set(key, String(value)); },
    removeItem(key) { storage.delete(key); },
    clear() { storage.clear(); }
  };

  const context = {
    console,
    document,
    localStorage,
    navigator: { onLine: true, geolocation: { getCurrentPosition() {} } },
    setTimeout,
    clearTimeout,
    setInterval: () => 0,
    clearInterval,
    Intl,
    Date,
    Math,
    JSON,
    URL: { createObjectURL: () => "blob:stub", revokeObjectURL() {} },
    Blob: class { constructor(parts) { this.parts = parts; } },
    FileReader: class { readAsDataURL() {} },
    Image: class {},
    fetch: () => Promise.reject(new Error("network disabled in tests")),
    AbortController: class { constructor() { this.signal = {}; } abort() {} },
    addEventListener() {},
    removeEventListener() {},
    scrollTo() {},
    webkit: undefined
  };
  context.window = context;
  context.globalThis = context;
  return {context, storage, localStorage, document, activeView, elementFor, elements, makeElement};
}

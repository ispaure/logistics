/* Obsidian-style graph searches run only inside the graph worker. */
function compileSearch(input) {
  if (input.length > 4096)
    throw Error("Search is limited to 4,096 characters.");
  let at = 0, depth = 0, needsText = false, needsScopes = false;
  const skip = () => {
    while (/\s/.test(input[at] || "!"))
      at++;
  };
  const wordOr = () => /^OR(?=\s|\)|\]|$)/.test(input.slice(at));
  const scopes = new Set([
    "file", "path", "content", "tag", "line", "section", "block", "task", "task-todo", "task-done",
    "match-case", "ignore-case"
  ]);

  function term(scope) {
    skip();
    const c = input[at];
    let value = "", pattern = false;
    if (c === "\"" || c === "/") {
      at++;
      pattern = c === "/";
      let bracket = false, closed = false;
      while (at < input.length) {
        const ch = input[at++];
        if (ch === c && !bracket) {
          closed = true;
          break;
        }
        if (ch === "\\" && at < input.length) {
          value += (pattern ? "\\" : "") + input[at++];
        } else {
          if (pattern && ch === "[")
            bracket = true;
          if (pattern && ch === "]")
            bracket = false;
          value += ch;
        }
      }
      if (!closed)
        throw Error("Close the quote or regular expression.");
    } else {
      while (at < input.length && !/[\s()[\]]/.test(input[at]))
        value += input[at++];
      if (!value)
        throw Error("Enter a search term.");
    }
    if (!scope || scope === "content")
      needsText = true;
    const compare = scope === "property" && value.match(/^(<=|>=|<|>)(.+)$/);
    const lower = value.toLocaleLowerCase();
    const regex = pattern ? [new RegExp(value, "iu"), new RegExp(value, "u")] : null;
    return (row, text, exactCase) => {
      const defaultFile = row.kind === "note" || row.kind === "canvas";
      const values = text === undefined ? (defaultFile ? [row.path, row.body || ""] : []) : [text];
      return values.some(s => {
        if (s === null)
          return scope === "property" && value === "null";
        if (compare) {
          const a = Number(s), b = Number(compare[2]);
          if (!Number.isFinite(a) || !Number.isFinite(b))
            return false;
          return ({"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b})[compare[1]];
        }
        const str = String(s);
        if (regex)
          return regex[+!!exactCase].test(str);
        const hay = exactCase ? str : str.toLocaleLowerCase();
        const needle = exactCase ? value : lower;
        if (scope === "tag") {
          const tag = needle.replace(/^#/, "");
          return hay === tag || hay.startsWith(tag + "/");
        }
        return hay.includes(needle);
      });
    };
  }

  function unit(scope) {
    skip();
    if (++depth > 48)
      throw Error("Search nesting exceeds 48 levels.");
    try {
      if (input[at] === "-") {
        at++;
        const child = unit(scope);
        return (...args) => !child(...args);
      }
      if (input[at] === "(") {
        at++;
        const group = expression(scope, ")");
        if (input[at++] !== ")")
          throw Error("Close the search group.");
        return group;
      }
      if (input[at] === "[") {
        at++;
        const start = at;
        let quote = "", escaped = false, bracket = false, nesting = 0;
        while (at < input.length) {
          const ch = input[at];
          if (escaped)
            escaped = false;
          else if (ch === "\\" && quote)
            escaped = true;
          else if (quote === "/" && ch === "[")
            bracket = true;
          else if (quote === "/" && ch === "]")
            bracket = false;
          else if (quote && ch === quote && !bracket)
            quote = "";
          else if (!quote) {
            if (ch === "\"" || ch === "/")
              quote = ch;
            else if (ch === "(")
              nesting++;
            else if (ch === ")")
              nesting--;
            else if (!nesting && (ch === ":" || ch === "]"))
              break;
          }
          at++;
        }
        const name = input.slice(start, at).trim();
        if (!name)
          throw Error("Enter a property name.");
        const advanced = /^[(/"]| OR /.test(name);
        const keyTest = advanced ? compileSearch("file:(" + name + ")").test : null;
        let test = null;
        if (input[at] === ":") {
          at++;
          test = expression("property", "]");
        }
        if (input[at++] !== "]")
          throw Error("Close the property filter.");
        return (row, _, cs) =>
                   Object.entries(row.properties || {})
                       .some(
                           ([k, v]) => (keyTest ? keyTest({path: k}, undefined, cs) :
                                            cs  ? k === name :
                                                  k.toLowerCase() === name.toLowerCase()) &&
                               (!test ||
                                (Array.isArray(v) ? v : [v]).some(item => test(row, item, cs))));
      }
      const operator = input.slice(at).match(/^([\w-]+):/);
      if (!operator)
        return term(scope);
      const op = operator[1];
      if (!scopes.has(op))
        throw Error("Unknown search operator “" + op + "”.");
      at += operator[0].length;
      if (op === "match-case" || op === "ignore-case") {
        const child = unit(scope);
        return (r, t) => child(r, t, op === "match-case");
      }
      if (!["file", "path", "tag"].includes(op))
        needsText = true;
      if (op === "section" || op === "block" || op.startsWith("task"))
        needsScopes = true;
      const child = unit(op);
      return (row, _, cs) => {
        if (op === "file")
          return child(row, row.path.split("/").pop(), cs);
        if (op === "path")
          return child(row, row.path, cs);
        if (op === "tag")
          return (row.tags || []).some(tag => child(row, tag, cs));
        if (row.kind !== "note" && row.kind !== "canvas")
          return false;
        const body = row.body || "";
        if (op === "content")
          return child(row, body, cs);
        const lines = row.lines || (row.lines = body.split(/\r\n?|\n/));
        if (op === "line")
          return lines.some(line => child(row, line, cs));
        const task = op.startsWith("task");
        const ranges = row.scopes?.[task ? "task" : op] || [];
        return ranges.some(
            ([start, end, done]) => (!task || op === "task" || done === (op === "task-done")) &&
                child(row, lines.slice(start, end).join("\n"), cs));
      };
    } finally {
      depth--;
    }
  }

  function expression(scope, end) {
    const alternatives = [];
    while (true) {
      const terms = [];
      skip();
      while (at < input.length && input[at] !== end && !wordOr()) {
        terms.push(unit(scope));
        skip();
      }
      if (!terms.length)
        throw Error("Enter a term on each side of OR.");
      alternatives.push(terms);
      if (!wordOr())
        break;
      at += 2;
    }
    return (r, t, cs) => alternatives.some(group => group.every(fn => fn(r, t, cs)));
  }
  if (!input.trim())
    return {test: () => true, needsText: false};
  const test = expression(null, null);
  return {test, needsText, needsScopes};
}

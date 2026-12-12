// Lexical coloring only. Oracle remains the SQL parser and execution authority.
const keywords = new Set(
  `SELECT FROM WHERE WITH AS DISTINCT ALL UNION INTERSECT MINUS
INSERT INTO VALUES UPDATE SET DELETE MERGE USING ON WHEN MATCHED THEN ELSE END
CREATE REPLACE ALTER DROP TRUNCATE TABLE VIEW INDEX SEQUENCE TRIGGER PROCEDURE FUNCTION
PACKAGE BODY BEGIN DECLARE RETURN RETURNS IS IF LOOP FOR WHILE EXIT EXCEPTION RAISE
JOIN INNER OUTER LEFT RIGHT FULL CROSS CONNECT BY START ORDER GROUP HAVING ASC DESC
NULL NOT AND OR IN EXISTS BETWEEN LIKE ESCAPE CASE OVER PARTITION FETCH FIRST NEXT ROWS ONLY
PRIMARY KEY FOREIGN REFERENCES UNIQUE CHECK CONSTRAINT DEFAULT NUMBER VARCHAR2 NVARCHAR2
CHAR NCHAR DATE TIMESTAMP INTERVAL CLOB BLOB RAW BOOLEAN INTEGER COMMIT ROLLBACK SAVEPOINT
GRANT REVOKE TO PUBLIC USER CURRENT_USER AUTHID DEFINER IN OUT ENABLE DISABLE BEFORE AFTER
EACH ROW OF NEW OLD TRUE FALSE NULLS LAST COUNT SUM MIN MAX AVG CAST COALESCE`.split(
    /\s+/,
  ),
);

export function highlightSql(source) {
  const output = [];
  const push = (kind, text) => {
    if (output.at(-1)?.kind === kind) output.at(-1).text += text;
    else output.push({ kind, text });
  };
  let i = 0;
  while (i < source.length) {
    const start = i;
    const tail = source.slice(i);
    if (tail.startsWith("--")) {
      const end = source.indexOf("\n", i);
      i = end < 0 ? source.length : end;
      push("comment", source.slice(start, i));
      continue;
    }
    if (tail.startsWith("/*")) {
      const end = source.indexOf("*/", i + 2);
      i = end < 0 ? source.length : end + 2;
      push("comment", source.slice(start, i));
      continue;
    }
    const alternative = /^(?:n?q)'(.)/i.exec(tail);
    if (alternative) {
      const delimiter = alternative[1];
      const close =
        { "[": "]", "{": "}", "(": ")", "<": ">" }[delimiter] || delimiter;
      const end = source.indexOf(`${close}'`, i + alternative[0].length);
      i = end < 0 ? source.length : end + 2;
      push("string", source.slice(start, i));
      continue;
    }
    const quote = /^(?:n)?'/i.exec(tail);
    if (quote || source[i] === '"') {
      const delimiter = quote ? "'" : '"';
      i += quote ? quote[0].length : 1;
      while (i < source.length) {
        if (source[i++] === delimiter) {
          if (source[i] === delimiter) i += 1;
          else break;
        }
      }
      push(quote ? "string" : "identifier", source.slice(start, i));
      continue;
    }
    const bind = /^:[A-Za-z][A-Za-z0-9_$#]*/.exec(tail);
    if (bind) {
      i += bind[0].length;
      push("bind", bind[0]);
      continue;
    }
    const number = /^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?/.exec(tail);
    if (number) {
      i += number[0].length;
      push("number", number[0]);
      continue;
    }
    const word = /^[A-Za-z_][A-Za-z0-9_$#]*/.exec(tail);
    if (word) {
      i += word[0].length;
      push(keywords.has(word[0].toUpperCase()) ? "keyword" : "text", word[0]);
      continue;
    }
    i += 1;
    push("text", source[start]);
  }
  return output;
}

import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { expect, it, vi } from "vitest";
import TableDetails from "../components/TableDetails.jsx";
import DdlTools from "../components/DdlTools.jsx";
import ConfirmAction from "../components/ConfirmAction.jsx";
import SqlText from "../components/SqlText.jsx";
import SqlResults from "../components/SqlResults.jsx";

const response = (data, status = 200) => ({
  ok: status < 400,
  status,
  json: async () => data,
});
const onError = () => false;
const detail = {
  columns: [
    { name: "ID", data_type: "NUMBER", filter_type: "number", position: 1 },
    { name: "LABEL", data_type: "VARCHAR2", filter_type: "text", position: 2 },
  ],
  preview: {
    columns: ["ID", "LABEL"],
    rows: [["1", "value"]],
    limit: 200,
    offset: 0,
    has_more: true,
    paging_supported: true,
    max_offset: 10000,
    cell_limit: 500,
    omitted_columns: 0,
    ordering: "Physical row order",
  },
};

it("pages and filters through protected POST, resets offsets and preserves literal filter values", async () => {
  const fetchMock = vi.fn(async (path, options) => {
    const body = JSON.parse(options.body);
    return response({
      ...detail,
      preview: {
        ...detail.preview,
        offset: body.offset,
        limit: body.limit,
        rows: [[String(body.offset + 1), "value"]],
      },
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  render(
    <TableDetails name="T" sessionToken="csrf" onSessionError={onError} />,
  );
  const user = userEvent.setup();
  await screen.findByText("Page 1");
  await user.selectOptions(screen.getByLabelText("Rows per page"), "50");
  await user.selectOptions(screen.getByLabelText("Sort records by"), "ID");
  await user.click(screen.getByRole("button", { name: "Apply browsing" }));
  await screen.findByText("Page 1");
  await user.click(screen.getByRole("button", { name: "Next records" }));
  await screen.findByText("Page 2");
  expect(JSON.parse(fetchMock.mock.lastCall[1].body).offset).toBe(50);
  await user.click(screen.getByRole("button", { name: "Add record filter" }));
  await user.selectOptions(screen.getByLabelText("Filter 1 column"), "LABEL");
  await user.selectOptions(
    screen.getByLabelText("Filter 1 comparison"),
    "contains",
  );
  await user.type(screen.getByLabelText("Filter 1 value"), "%_private");
  await user.click(screen.getByRole("button", { name: "Apply browsing" }));
  await screen.findByText("Page 1");
  const [path, options] = fetchMock.mock.lastCall;
  expect(path).toBe("/api/tables/browse");
  expect(options.method).toBe("POST");
  expect(options.headers["X-CSRF-Token"]).toBe("csrf");
  expect(options.headers["X-Session-Token"]).toBe("csrf");
  expect(JSON.parse(options.body)).toMatchObject({
    name: "T",
    limit: 50,
    offset: 0,
    sort_column: "ID",
    filters: [{ column: "LABEL", operator: "contains", value: "%_private" }],
  });
  await user.click(screen.getByRole("button", { name: "Reset browsing" }));
  await screen.findByText("Page 1");
  expect(JSON.parse(fetchMock.mock.lastCall[1].body).filters).toEqual([]);
});

it("keeps filter controls available after a rejected filter and permits correction", async () => {
  let rejected = false;
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      rejected
        ? response(
            {
              error: {
                code: "invalid_filter",
                message: "Enter an Oracle number.",
              },
            },
            422,
          )
        : response(detail),
    ),
  );
  render(
    <TableDetails name="T" sessionToken="csrf" onSessionError={onError} />,
  );
  const user = userEvent.setup();
  await screen.findByText("Page 1");
  await user.click(screen.getByRole("button", { name: "Add record filter" }));
  await user.type(screen.getByLabelText("Filter 1 value"), "wrong");
  rejected = true;
  await user.click(screen.getByRole("button", { name: "Apply browsing" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Enter an Oracle number",
  );
  expect(screen.getByLabelText("Filter 1 value")).toHaveValue("wrong");
  rejected = false;
  await user.click(screen.getByRole("button", { name: "Reset browsing" }));
  await screen.findByText("Page 1");
  expect(screen.queryByRole("alert")).toBeNull();
});

it("hides stale DDL during refresh and applies the SQL editor byte limit to Unicode", async () => {
  let resolve;
  let refreshing = false;
  const definition = {
    kind: "PACKAGE BODY",
    name: "P",
    sql: "CREATE OR REPLACE PACKAGE BODY P AS END;\n/",
    source: "USER_SOURCE",
    notes: [],
  };
  const fetchMock = vi.fn((path) =>
    Promise.resolve(
      path === "/api/objects"
        ? response({ objects: [{ name: "P", kind: "PACKAGE BODY" }] })
        : refreshing
          ? new Promise((done) => {
              resolve = done;
            })
          : response(definition),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);
  const props = {
    token: "csrf",
    selection: "PACKAGE BODY:P",
    revision: 0,
    onError,
    onEdit: vi.fn(),
  };
  const view = render(<DdlTools {...props} />);
  await screen.findByLabelText("Creation DDL");
  expect(
    fetchMock.mock.calls.some(([path]) => path.includes("kind=PACKAGE+BODY")),
  ).toBe(true);
  fireEvent.change(screen.getByLabelText("Creation DDL"), {
    target: { value: "é".repeat(32769) },
  });
  expect(
    screen.getByRole("button", { name: "Edit in SQL editor" }),
  ).toBeDisabled();
  refreshing = true;
  view.rerender(<DdlTools {...props} revision={1} />);
  expect(screen.queryByRole("button", { name: "Export .sql" })).toBeNull();
  expect(screen.getByText("Loading object DDL…")).toBeInTheDocument();
  await act(async () =>
    resolve(response({ ...definition, sql: "refreshed source" })),
  );
  expect(await screen.findByLabelText("Creation DDL")).toHaveValue(
    "refreshed source",
  );
});

function DialogHarness() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>Open confirmation</button>
      {open && (
        <ConfirmAction
          title="Confirm change"
          onConfirm={() => setOpen(false)}
          onCancel={() => setOpen(false)}
        >
          <p>Review the operation.</p>
        </ConfirmAction>
      )}
    </>
  );
}

it("traps dialog focus, blocks the background, and restores focus and scrolling on Escape", async () => {
  document.body.style.overflow = "auto";
  const { container } = render(<DialogHarness />);
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Open confirmation" }));
  expect(await screen.findByRole("alertdialog")).toBeInTheDocument();
  expect(container.inert).toBe(true);
  expect(document.body.style.overflow).toBe("hidden");
  expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
  await user.tab({ shift: true });
  expect(
    screen.getByRole("button", { name: "Confirm execution" }),
  ).toHaveFocus();
  await user.tab();
  expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(container.inert).not.toBe(true);
  expect(
    screen.getByRole("button", { name: "Open confirmation" }),
  ).toHaveFocus();
  expect(document.body.style.overflow).toBe("auto");
  document.body.style.overflow = "";
});

it("synchronizes SQL overlay scroll and viewport after native scrollbar or resize changes", () => {
  let resize;
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback) {
        resize = callback;
      }
      observe() {}
      disconnect() {}
    },
  );
  const { container } = render(
    <SqlText
      id="source"
      value={"SELECT 1 FROM dual;\n".repeat(30)}
      onChange={() => {}}
    />,
  );
  const input = container.querySelector("textarea");
  const overlay = container.querySelector("pre");
  Object.defineProperty(input, "clientWidth", {
    configurable: true,
    value: 300,
  });
  Object.defineProperty(input, "clientHeight", {
    configurable: true,
    value: 180,
  });
  input.scrollTop = 55;
  input.scrollLeft = 22;
  fireEvent.scroll(input);
  expect(overlay.scrollTop).toBe(55);
  expect(overlay.scrollLeft).toBe(22);
  expect(overlay.style.width).toBe("302px");
  Object.defineProperty(input, "clientWidth", { value: 400 });
  resize();
  expect(overlay.style.width).toBe("402px");
});

it("reports export failures instead of claiming a successful download", async () => {
  vi.stubGlobal(
    "URL",
    class extends URL {
      static createObjectURL() {
        throw new Error("Denied");
      }
    },
  );
  render(
    <SqlResults
      result={{
        completed: true,
        statement_count: 1,
        results: [
          {
            index: 1,
            kind: "query",
            line: 1,
            elapsed_ms: 1,
            preview: detail.preview,
          },
        ],
      }}
    />,
  );
  await userEvent.click(
    screen.getByRole("button", { name: "Export statement 1 CSV" }),
  );
  await waitFor(() =>
    expect(screen.getByRole("alert")).toHaveTextContent(
      "CSV download is unavailable",
    ),
  );
});

it.each([false, true])(
  "clears stale CSV feedback for new query results (failed export: %s)",
  async (fail) => {
    vi.stubGlobal(
      "URL",
      class extends URL {
        static createObjectURL() {
          if (fail) throw new Error("Denied");
          return "blob:query-results";
        }
        static revokeObjectURL = vi.fn();
      },
    );
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const result = {
      completed: true,
      statement_count: 1,
      results: [
        {
          index: 1,
          kind: "query",
          line: 1,
          elapsed_ms: 1,
          preview: detail.preview,
        },
      ],
    };
    const view = render(<SqlResults result={result} />);
    await userEvent.click(
      screen.getByRole("button", { name: "Export statement 1 CSV" }),
    );
    expect(screen.getByRole(fail ? "alert" : "status")).toBeInTheDocument();
    view.rerender(<SqlResults result={null} />);
    view.rerender(<SqlResults result={{ ...result }} />);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();
    await userEvent.click(
      screen.getByRole("button", { name: "Export statement 1 CSV" }),
    );
    expect(screen.getByRole(fail ? "alert" : "status")).toBeInTheDocument();
  },
);

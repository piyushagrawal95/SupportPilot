import test from "node:test";
import assert from "node:assert/strict";

import { formatApiError } from "./apiError.js";

test("formatApiError handles string, FastAPI 422 array, nested message object, and fallback", () => {
  assert.equal(formatApiError({ detail: "Simple error" }), "Simple error");

  assert.equal(
    formatApiError({
      detail: [
        { loc: ["body", "content"], msg: "String should have at least 3 characters" },
        { loc: ["body", "action"], msg: "Field required" },
      ],
    }),
    "content: String should have at least 3 characters; action: Field required"
  );

  assert.equal(
    formatApiError({ detail: { code: "limit_reached", message: "Free limit reached." } }),
    "Free limit reached."
  );

  assert.equal(formatApiError(null, "Default fallback"), "Default fallback");
});

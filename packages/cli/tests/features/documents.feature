Feature: Documents through the CLI
  The CLI is a thin client over the generated API client, so these scenarios
  exercise the whole stack: CLI -> HTTP -> FastAPI -> Postgres row-level security.

  Background:
    Given the users matrix is seeded

  Scenario Outline: Each user sees only the documents the database lets them see
    When <user> lists documents
    Then the command succeeds
    And the output lists exactly "<titles>"

    Examples:
      | user  | titles                                      |
      | alice | Alice draft, Eng retro, Eng roadmap, Sales plan |
      | bob   | Bob notes, Eng retro, Eng roadmap           |
      | carol | Sales plan                                  |
      | dave  |                                             |
      | erin  | Eng retro, Eng roadmap                      |

  Scenario Outline: Reading a document
    When <user> gets document "<doc>"
    Then the command <outcome>

    Examples:
      | user  | doc        | outcome                         |
      | bob   | Eng roadmap | succeeds                        |
      | carol | Eng roadmap | fails with "HTTP 404"           |
      | dave  | Bob notes  | fails with "HTTP 404"           |

  Scenario Outline: Renaming a document
    When <user> renames document "<doc>" to "Renamed"
    Then the command <outcome>

    Examples:
      | user  | doc        | outcome                |
      | alice | Eng roadmap | succeeds               |
      | bob   | Eng roadmap | fails with "HTTP 403"  |
      | carol | Eng roadmap | fails with "HTTP 404"  |

  Scenario Outline: Deleting a document
    When <user> deletes document "<doc>"
    Then the command <outcome>

    Examples:
      | user  | doc        | outcome                |
      | bob   | Bob notes  | succeeds               |
      | alice | Eng retro  | fails with "HTTP 403"  |
      | dave  | Bob notes  | fails with "HTTP 404"  |

  Scenario Outline: Creating a document in a group
    When <user> creates a document in group "<group>"
    Then the command <outcome>

    Examples:
      | user  | group | outcome                |
      | alice | eng   | succeeds               |
      | bob   | sales | fails with "HTTP 403"  |
      | dave  | eng   | fails with "HTTP 403"  |
      | erin  | eng   | fails with "HTTP 403"  |

  Scenario: A private document stays private
    When bob creates a private document titled "Secret"
    Then the command succeeds
    When alice lists documents
    Then the output does not mention "Secret"

  Scenario Outline: Searching only looks inside what you can see
    When <user> searches documents for "<text>"
    Then the command succeeds
    And the output lists exactly "<titles>"

    Examples:
      | user  | text    | titles                 |
      | alice | eng     | Eng retro, Eng roadmap |
      | alice | ENG     | Eng retro, Eng roadmap |
      | bob   | roadmap | Eng roadmap            |
      | carol | eng     |                        |
      | alice | %       |                        |

  Scenario: Paging walks through every visible document exactly once
    When alice lists documents with a page size of 3
    Then the command succeeds
    And the output lists exactly "Alice draft, Eng retro, Sales plan"
    And the output offers a next page
    When alice asks for the next page
    Then the command succeeds
    And the output lists exactly "Eng roadmap"
    And the output offers no next page

  Scenario: A page size that fits everything has no next page
    When dave lists documents with a page size of 3
    Then the command succeeds
    And the output offers no next page

  Scenario: A garbled cursor is rejected
    When alice lists documents after the cursor "not-a-cursor"
    Then the command fails with "HTTP 400"

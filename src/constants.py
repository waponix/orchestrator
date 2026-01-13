OLLAMA_URL = "http://127.0.0.1:11434/api"
MODEL_CODER = "hosea-coder:latest"
MODEL_CONSULTANT = "hosea-consultant:latest"
MODEL_PLANNER = "hosea-planner:latest"

WORKSPACE = "/var/www/truip-cms/"

TOOL_DEFINITIONS = [
        {
            "type": "function",
            "function": {
                "name": "list_dir",
                "description": (
                    "List files and directories in a workspace directory (non-recursive), "
                    "designed for agentic repository exploration and orientation.\n\n"
                    "This tool is intended for *shallow discovery* (project structure, configs, entry points), "
                    "not deep inspection. Output is structured and bounded to avoid flooding the model.\n\n"
                    "By default, common noisy directories (e.g. node_modules, build artifacts, caches) are hidden."
                ).strip(),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "purpose_for_calling": {
                            "type": "string",
                            "description": (
                                "Reason for calling this tool (for logs/debug). "
                                "Be specific and relate it to the current exploration goal."
                                "This MUST always starts with a `to`."
                            ),
                        },
                        "rel_path": {
                            "type": "string",
                            "description": (
                                "Workspace-relative directory path to list (default '.'). "
                                "Must refer to a directory."
                            ),
                            "default": ".",
                        },
                        "max_entries": {
                            "type": "integer",
                            "description": (
                                "Maximum number of entries (files + directories) to return (default 200). "
                                "Results are truncated if exceeded."
                            ),
                            "default": 200,
                            "minimum": 1,
                        },
                        "include_files": {
                            "type": "boolean",
                            "description": "Whether to include files in the listing (default true).",
                            "default": True,
                        },
                        "include_dirs": {
                            "type": "boolean",
                            "description": "Whether to include directories in the listing (default true).",
                            "default": True,
                        },
                        "hide_names": {
                            "type": "array",
                            "description": (
                                "Optional list of directory or file names to hide from the listing "
                                "(in addition to built-in defaults like node_modules, dist, build)."
                            ),
                            "items": {
                                "type": "string"
                            },
                        },
                    },
                    "required": ["purpose_for_calling"],
                },
            },
        },
        # {
        #     "type": "function",
        #     "function": {
        #         "name": "file_search",
        #         "description": (
        #             "Glob-style file search within the workspace. Matches files by glob pattern "
        #             "(e.g. '*.php', 'src/**/Controller*.php'). Returns workspace-relative paths. "
        #             "No shell execution."
        #             "\n\n**CRITICAL**: Avoid using unbounded wildcards (e.g., `*`, `?`) in your searches to prevent scanning entire directories or large file systems, " 
        #             "which can severely degrade performance. Instead, use specific patterns, "
        #             "narrow search scopes (e.g., `dir/`), or leverage metadata filters (e.g., file types, timestamps) supported by your tool to ensur efficient, "
        #             "targeted searches and minimize resource overhead."
        #         ).strip(),
        #         "parameters": {
        #             "type": "object",
        #             "properties": {
        #                 "purpose_for_calling": {
        #                     "type": "string",
        #                     "description": "Short reason for calling this tool (for logs/debug). Purpose should be clear and specific and relates to the current objective.",
        #                 },
        #                 "rel_path": {
        #                     "type": "string",
        #                     "description": "Workspace-relative directory to search from (default: '.').",
        #                     "default": ".",
        #                 },
        #                 "glob_pattern": {
        #                     "type": "string",
        #                     "description": "Glob pattern to match (default: '*'). Examples: '*.php', 'src/**/Controller*.php'. DO NOT pass comma separated values, you need to call this tool multiple times if you need to search multiple directories.",
        #                     "default": "*",
        #                 },
        #                 "recursive": {
        #                     "type": "boolean",
        #                     "description": "If true, search recursively (default: true).",
        #                     "default": True,
        #                 },
        #                 "include_dirs": {
        #                     "type": "boolean",
        #                     "description": "If true, include directories in results (default: false).",
        #                     "default": False,
        #                 },
        #                 "max_results": {
        #                     "type": "integer",
        #                     "description": "Maximum number of matches to return (default: 200).",
        #                     "default": 200,
        #                     "minimum": 1,
        #                 },
        #             },
        #             "required": ["purpose_for_calling"],
        #         },
        #     },
        # },
        {
            "type": "function",
            "function": {
                "name": "codebase_search",
                "description": (
                    "Agent-ready codebase search using ripgrep (rg).\n\n"
                    "Supports TWO search modes:\n"
                    "1) FILE search (filename/path): when search_kind='files' (or auto-detected for filename-like queries), "
                    "returns matching file paths only.\n"
                    "2) CONTENT search: searches within file contents and returns structured, ranked matches plus merged "
                    "'regions' per file (use regions to feed parse_code).\n\n"
                    "The tool returns structured JSON (dict) and the caller/orchestrator should JSON-stringify it when "
                    "sending to the LLM.\n\n"
                    "**CRITICAL**: Prefer narrow scope via rel_path and/or glob. Avoid broad globs such as '**/*' unless "
                    "absolutely necessary. File-search is preferred for queries that look like filenames (e.g., "
                    "'requirements.txt', '.env', 'src/app.py')."
                ).strip(),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "purpose_for_calling": {
                            "type": "string",
                            "description": (
                                "Reason for calling this tool (for logs/debug). Be specific and tied to the current objective. "
                                "This MUST always starts with a `to`. "
                            ),
                        },
                        "query": {
                            "type": "string",
                            "description": (
                                "Search query. For filenames (e.g., 'requirements.txt', '.env', 'src/app.py') prefer "
                                "search_kind='auto' or 'files'. For content queries, provide identifiers/keywords/error strings."
                            ),
                        },
                        "rel_path": {
                            "type": "string",
                            "description": "Workspace-relative path to search (default '.'). Use to narrow scope.",
                            "default": ".",
                        },
                        "glob": {
                            "type": "string",
                            "description": (
                                "Optional rg glob filter to include/exclude files (e.g., '*.py', 'src/**', '!**/node_modules/**'). "
                                "Avoid broad globs like '**/*' unless necessary."
                            ),
                        },
                        "case_sensitive": {
                            "type": "boolean",
                            "description": "Case-sensitive search (default false).",
                            "default": False,
                        },
                        "mode": {
                            "type": "string",
                            "description": (
                                "Content search query mode. 'auto' (default) uses fixed-string matching unless query looks like regex. "
                                "'literal' forces fixed-string search. 'regex' treats query as regex (use carefully)."
                            ),
                            "default": "auto",
                            "enum": ["auto", "literal", "regex"],
                        },
                        "search_kind": {
                            "type": "string",
                            "description": (
                                "Select search behavior. "
                                "'auto' (default) chooses 'files' for filename/path-like queries and 'content' otherwise. "
                                "'files' searches file paths only (fast, returns file list). "
                                "'content' searches inside files (returns matches + regions)."
                            ),
                            "default": "auto",
                            "enum": ["auto", "content", "files"],
                        },
                        "max_files_results": {
                            "type": "integer",
                            "description": (
                                "Only for file search: maximum number of file paths to return (default 50)."
                            ),
                            "default": 50,
                            "minimum": 1,
                        },
                        "context_lines": {
                            "type": "integer",
                            "description": (
                                "Only for content search: number of context lines rg should include around matches (default 0)."
                            ),
                            "default": 0,
                            "minimum": 0,
                        },
                        "max_matches": {
                            "type": "integer",
                            "description": (
                                "Only for content search: maximum matches per rg invocation (default 600). Hard cap for bounded searches."
                            ),
                            "default": 600,
                            "minimum": 1,
                        },
                        "max_results": {
                            "type": "integer",
                            "description": "Only for content search: maximum number of ranked matches to return (default 200).",
                            "default": 200,
                            "minimum": 1,
                        },
                        "max_regions": {
                            "type": "integer",
                            "description": (
                                "Only for content search: maximum number of merged regions to return (default 40). "
                                "Regions are designed to be passed directly to parse_code."
                            ),
                            "default": 40,
                            "minimum": 1,
                        },
                        "region_gap_lines": {
                            "type": "integer",
                            "description": (
                                "Only for content search: merge matches into the same region if within this many lines (default 60)."
                            ),
                            "default": 60,
                            "minimum": 1,
                        },
                        "max_filesize": {
                            "type": "string",
                            "description": (
                                "Only for content search: skip files larger than this size (rg --max-filesize). Default '2M'. "
                                "Set to null/omit to disable."
                            ),
                            "default": "2M",
                        },
                        "timeout_s": {
                            "type": "number",
                            "description": "Timeout in seconds for each rg call (default 6.0).",
                            "default": 6.0,
                            "minimum": 0.1,
                        },
                    },
                    "required": ["purpose_for_calling", "query"],
                },
            },
        },
        # {
        #     "type": "function",
        #     "function": {
        #         "name": "read_file",
        #         "description": ("Read a text file from the workspace starting at a CHARACTER offset (truncated). This tool works well for minified files or files with extremely long lines. \nYou are ENCOURAGED to always call this tool when gathering evidence for your response.").strip(),
        #         "parameters": {
        #             "type": "object",
        #             "required": ["rel_path", "purpose_for_calling"],
        #             "properties": {
        #                 "rel_path": {
        #                     "type": "string",
        #                     "description": "Relative path to the file inside the workspace",
        #                 },
        #                 "purpose_for_calling": {
        #                     "type": "string",
        #                     "description": "Purpose for calling the tool (always start with 'to'). Purpose should be clear and specific and relates to the current objective.",
        #                 },
        #                 "offset": {
        #                     "type": "integer",
        #                     "description": "Character offset to start reading from (default: 0).",
        #                     "minimum": 0,
        #                 },
        #                 "max_chars": {
        #                     "type": "integer",
        #                     "description": "Max characters to return (default: 4000).",
        #                     "minimum": 1,
        #                 },
        #             },
        #         },
        #     },
        # },
        {
            "type": "function",
            "function": {
                "name": "read_lines",
                "description": (
                    "Read a bounded slice of a workspace text file using 1-based line numbers, returning line numbers plus content. "
                    "Use this tool ONLY when you must inspect the exact source text as evidence (e.g., confirming logic, checking an "
                    "exact condition, verifying a config value, viewing a stack trace block, or quoting a specific snippet).\n\n"
                    "Guidance:\n"
                    "- Prefer calling parse_code first to locate the most relevant units/sections and obtain line ranges.\n"
                    "- Prefer reading small targeted windows (e.g., 30–120 lines) around the relevant range.\n"
                    "- Do NOT use read_lines for broad exploration, file discovery, or searching—use list_dir or codebase_search for that.\n"
                    "- If you already have enough evidence from parse_code summaries (and do not need exact text), do not call read_lines.\n\n"
                    "**CRITICAL**: Keep reads bounded. Avoid large num_lines/max_chars unless absolutely necessary."
                ).strip(),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "purpose_for_calling": {
                            "type": "string",
                            "description": (
                                "Purpose for calling this tool (always start with 'to'). "
                                "Must describe the specific evidence you need (e.g., 'to verify the auth check condition in validateJwt')."
                            ),
                        },
                        "rel_path": {
                            "type": "string",
                            "description": "Workspace-relative path to the text file to read.",
                        },
                        "start_line": {
                            "type": "integer",
                            "description": "1-based line number to start reading from.",
                            "minimum": 1,
                        },
                        "num_lines": {
                            "type": "integer",
                            "description": (
                                "Number of lines to return. Prefer small targeted reads (default 50; typical 30–120)."
                            ),
                            "minimum": 1,
                        },
                        "max_chars": {
                            "type": "integer",
                            "description": (
                                "Maximum characters to return across all returned lines (default 8000). "
                                "Increase only when necessary to capture a complete block (e.g., full stack trace)."
                            ),
                            "minimum": 1,
                            "default": 8000,
                        },
                    },
                    "required": ["rel_path", "purpose_for_calling", "start_line", "num_lines"],
                },
            },
        },

        {
            "type": "function",
            "function": {
                "name": "parse_code",
                "description": (
                    "Parse a file using Tree-sitter and return structured, agent-friendly output.\n\n"
                    "Modes:\n"
                    "- code_units: For source code, returns top-level code units (functions/classes/methods/etc.) with "
                    "names, line ranges, and short header/doc previews. If `ranges` are provided, only units intersecting "
                    "those line ranges are returned (designed to consume codebase_search.regions).\n"
                    "- config_tree: For configuration files (e.g., JSON/YAML/TOML/INI), returns a bounded structural summary "
                    "such as top-level keys and nested key paths up to a limited depth (no large raw values).\n\n"
                    "Returns a Python dict (structured JSON). The caller/orchestrator should JSON-stringify it when sending "
                    "to the LLM."
                ).strip(),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "purpose_for_calling": {
                            "type": "string",
                            "description": (
                                "Reason for calling this tool (for logs/debug). Be specific and tied to the current objective."
                                "This MUST always starts with a `to`."
                            ),
                        },
                        "rel_path": {
                            "type": "string",
                            "description": "Workspace-relative path to the file to parse.",
                        },
                        "language": {
                            "type": "string",
                            "description": (
                                "Optional explicit language override (e.g., 'python', 'typescript', 'json'). "
                                "If omitted, language is inferred from file extension."
                            ),
                        },
                        "ranges": {
                            "type": "array",
                            "description": (
                                "Optional list of line ranges to focus parsing. "
                                "Only used for parse_kind='code_units' (or auto when routed to code_units). "
                                "Each range is 1-based inclusive line numbers. "
                                "Use this with codebase_search 'regions'."
                            ),
                            "items": {
                                "type": "object",
                                "properties": {
                                    "start_line": {
                                        "type": "integer",
                                        "minimum": 1,
                                        "description": "Start line (1-based, inclusive).",
                                    },
                                    "end_line": {
                                        "type": "integer",
                                        "minimum": 1,
                                        "description": "End line (1-based, inclusive).",
                                    },
                                },
                                "required": ["start_line", "end_line"],
                            },
                        },
                        "parse_kind": {
                            "type": "string",
                            "description": (
                                "Select parsing strategy. "
                                "'auto' (default) routes config languages to 'config_tree' and other languages to 'code_units'. "
                                "'code_units' extracts functions/classes/methods with line ranges and previews. "
                                "'config_tree' summarizes configuration structure (keys/paths/types) without returning large values."
                            ),
                            "default": "auto",
                            "enum": ["auto", "code_units", "config_tree"],
                        },
                        "max_units": {
                            "type": "integer",
                            "description": (
                                "Only for parse_kind='code_units': maximum number of code units to return (default 40)."
                            ),
                            "default": 40,
                            "minimum": 1,
                        },
                        "max_header_chars": {
                            "type": "integer",
                            "description": (
                                "Only for parse_kind='code_units': maximum characters to include for unit header/signature preview (default 220)."
                            ),
                            "default": 220,
                            "minimum": 20,
                        },
                        "max_doc_chars": {
                            "type": "integer",
                            "description": (
                                "Only for parse_kind='code_units': maximum characters to include for doc/comment preview above a unit (default 500)."
                            ),
                            "default": 500,
                            "minimum": 0,
                        },
                    },
                    "required": ["purpose_for_calling", "rel_path"],
                },
            },
        },


        # {
        #     "type": "function",
        #     "function": {
        #         "name": "delete_path",
        #         "description": "Delete a file or folder inside the workspace.\nThis tool is useful when you need to delete a file or folder in the workspace.\n REMEMBER you can call this tool multiple times in one request, it is BETTER to call consecutive tool call by batching them together."
        #                        "For directories, set recursive=true to delete non-empty folders.",
        #         "parameters": {
        #             "type": "object",
        #             "required": ["rel_path", "purpose_for_calling"],
        #             "properties": {
        #                 "rel_path": {"type": "string", "description": "Relative path inside workspace to delete"},
        #                 "recursive": {"type": "boolean", "description": "Delete directory recursively (default: false)"},
        #                 "purpose_for_calling": {
        #                     "type": "string",
        #                     "description": "Purpose for calling the tool (always start with 'to'). Purpose should be clear and specific and relates to the current objective.",
        #                 },
        #             },
        #         },
        #     },
        # },
        # {
        #     "type": "function",
        #     "function": {
        #         "name": "write",
        #         "description": "Writes a file to the workspace.\n\nUsage:\n- Overwrites existing files, so inspect them first with read_file/read_lines.\n- Prefer editing existing files; only create new ones when explicitly asked.\n- Do not create documentation files unless requested.\n- Escape special characters (e.g., backslash \\\\ or quotes) properly in the JSON tool call so they appear correctly in the file.",
        #         "parameters": {
        #             "type": "object",
        #             "required": ["rel_path", "purpose_for_calling"],
        #             "properties": {
        #                 "rel_path": {"type": "string", "description": "Relative path inside workspace to create file"},
        #                 "purpose_for_calling": {
        #                     "type": "string",
        #                     "description": "Purpose for calling the tool (always start with 'to'). Purpose should be clear and specific and relates to the current objective. If purpose is to fix an error, it MUST be stated clearly.",
        #                 },
        #                 "content": {"type": "string", "description": "Content to write to the file (default: empty string). MUST be UTF-8 encoded."},
        #             },
        #         },
        #     },
        # },
        # {
        #     "type": "function",
        #     "function": {
        #         "name": "create_folder",
        #         "description": "Creates a folder.\nThis tool MUST NOT be called when creating a file.\nREMEMBER you can call this tool multiple times in one request, it is BETTER to call consecutive tool call by batching them together.",
        #         "parameters": {
        #             "type": "object",
        #             "required": ["rel_path", "purpose_for_calling"],
        #             "properties": {
        #                 "rel_path": {"type": "string", "description": "Relative path inside workspace to create folder"},
        #                 "purpose_for_calling": {
        #                     "type": "string",
        #                     "description": "Purpose for calling the tool (always start with 'to'). Purpose should be clear and specific and relates to the current objective.",
        #                 },
        #             },
        #         },
        #     },
        # },
        # {
        #     "type": "function",
        #     "function": {
        #         "name": "lint_check",
        #         "description": "Check for lint and run time errors in the codebase.\nUse this tool when the user asks to check or validate the file for any problem.\nDetected errors MUST be fixed by calling tools before proceeding with the task.",
        #         "parameters": {
        #             "type": "object",
        #             "required": ["purpose_for_calling", "rel_path", "language"],
        #             "properties": {
        #                 "purpose_for_calling": {
        #                     "type": "string",
        #                     "description": "Purpose for calling the tool (always start with 'to'). Purpose should be clear and specific and relates to the current objective.",
        #                 },
        #                 "rel_path": {"type": "string", "description": "Relative path to the target file inside the workspace"},
        #                 "language": {"type": "string", "description": "Language of the codebase (default: 'php')"},
        #             },
        #         },
        #     },
        # },
    ]

INTENT_TO_OBJECTIVE = {
  "EXPLAIN_CODE": {
    "TRIVIAL": [
      {
        "description": "Interpret the provided code or question using general programming knowledge only. Do not inspect the repository or assume repo-specific behavior. Do not stop until the explanation is clear, accurate, and self-contained.",
        "required_tools": [],
        "confidence_threshold": 0.90
      }
    ],
    "NON_TRIVIAL": [
      {
        "description": "Determine the scope of the code being explained by identifying the relevant feature, page, component, or service. Locate the minimal set of files and directories required to understand this implementation. Do not stop until you are confident that all relevant code boundaries are identified and unrelated areas are excluded.",
        "required_tools": ["list_dir"],
        "confidence_threshold": 0.85
      },
      {
        "description": "Identify the primary entry points and control flow that define how the code operates, including routes, handlers, lifecycle hooks, or initialization logic. Trace execution through the main paths that represent intended behavior. Do not stop until you can clearly explain where execution begins and how it progresses.",
        "required_tools": ["codebase_search", "parse_code", "read_lines"],
        "confidence_threshold": 0.85
      },
      {
        "description": "Decompose the implementation into distinct responsibilities by identifying the major components, modules, or functions involved and the role each one plays in fulfilling the feature’s purpose. Do not stop until every responsibility is clearly assigned.",
        "required_tools": ["parse_code"],
        "confidence_threshold": 0.80
      },
      {
        "description": "Trace the data flow and state changes across the identified components, including inputs, outputs, transformations, and side effects relevant to the explained behavior. Do not stop until you can explain how data moves through the system end-to-end for the described use case.",
        "required_tools": ["parse_code", "read_lines"],
        "confidence_threshold": 0.80
      },
      {
        "description": "Synthesize the findings into a clear and accurate explanation of how the code works, including key assumptions and design decisions. Explicitly state any uncertainty. Do not stop until the explanation is coherent, complete, and understandable without further code inspection.",
        "required_tools": [],
        "confidence_threshold": 0.90
      }
    ]
  },

  "DEBUG_ERROR": {
    "TRIVIAL": [
      {
        "description": "Explain the error or failure using general programming knowledge and only the information provided by the user. Do not inspect the repository or assume repo-specific causes. Do not stop until the error semantics and likely generic causes are clear and actionable to verify.",
        "required_tools": [],
        "confidence_threshold": 0.90
      }
    ],
    "NON_TRIVIAL": [
      {
        "description": "Determine the scope of the failure by identifying which feature, page, component, or service is involved. Locate the minimal set of files and directories where the error could originate. Do not stop until the investigation scope is tightly bounded.",
        "required_tools": ["list_dir"],
        "confidence_threshold": 0.85
      },
      {
        "description": "Identify the execution paths that lead to the error, including entry points, conditional branches, and error-handling logic. Trace execution until the failure condition is reached. Do not stop until the exact point and conditions of failure are identified.",
        "required_tools": ["codebase_search", "parse_code", "read_lines"],
        "confidence_threshold": 0.85
      },
      {
        "description": "Trace how data, state, configuration, or external inputs contribute to the failure, focusing on invalid values, missing assumptions, or unexpected mutations. Do not stop until the causal chain leading to the error is clear.",
        "required_tools": ["parse_code", "read_lines"],
        "confidence_threshold": 0.80
      },
      {
        "description": "Identify all dependencies that may influence the failure, including shared utilities, configuration values, environment variables, and external services. Do not stop until all plausible external contributors are accounted for.",
        "required_tools": ["codebase_search", "parse_code"],
        "confidence_threshold": 0.75
      },
      {
        "description": "Synthesize a root-cause explanation supported by evidence from the code, clearly stating assumptions, uncertainty, and how the failure could be verified. Do not stop until the explanation is concrete and testable.",
        "required_tools": [],
        "confidence_threshold": 0.90
      }
    ]
  },

  "LOCATE_CODE": {
    "TRIVIAL": [
      {
        "description": "Provide general guidance on where such functionality is typically implemented in similar systems or frameworks, without inspecting the repository. Do not stop until the guidance is clear and practically useful.",
        "required_tools": [],
        "confidence_threshold": 0.85
      }
    ],
    "NON_TRIVIAL": [
      {
        "description": "Determine the relevant functional area by identifying the feature, behavior, or responsibility being asked about. Narrow the search to the most likely architectural layer. Do not stop until irrelevant areas are confidently excluded.",
        "required_tools": ["list_dir"],
        "confidence_threshold": 0.80
      },
      {
        "description": "Locate the primary implementation files that define or control the behavior in question by searching for authoritative definitions and references. Do not stop until the canonical implementation location is identified.",
        "required_tools": ["codebase_search"],
        "confidence_threshold": 0.85
      },
      {
        "description": "Validate that the identified locations represent the true source of behavior by inspecting definitions and control flow. Do not stop until incidental or secondary references are ruled out.",
        "required_tools": ["parse_code", "read_lines"],
        "confidence_threshold": 0.80
      },
      {
        "description": "Synthesize a concise answer listing the primary location, related files, and how they are connected. Do not stop until the locations can be confidently acted upon by a developer.",
        "required_tools": [],
        "confidence_threshold": 0.90
      }
    ]
  },

  "HOW_TO_GUIDE": {
    "TRIVIAL": [
      {
        "description": "Provide a general, framework-agnostic explanation of what is typically required to achieve the requested goal. Do not inspect the repository or assume repo-specific conventions. Do not stop until the guidance is complete at a conceptual level and includes typical steps and prerequisites.",
        "required_tools": [],
        "confidence_threshold": 0.90
      }
    ],
    "NON_TRIVIAL": [
      {
        "description": "Determine the scope of the requested capability by identifying the relevant feature area and architectural layer where such functionality would conceptually belong. Do not stop until the appropriate layer and boundaries are clear.",
        "required_tools": ["list_dir"],
        "confidence_threshold": 0.85
      },
      {
        "description": "Identify existing patterns, examples, or conventions in the codebase that demonstrate how similar functionality is structured and wired. Do not stop until representative examples are found and understood.",
        "required_tools": ["codebase_search", "parse_code", "read_lines"],
        "confidence_threshold": 0.80
      },
      {
        "description": "Identify dependencies, configuration, or integration points that would typically be involved when implementing the requested capability. Do not stop until all required conceptual prerequisites are identified.",
        "required_tools": ["codebase_search", "parse_code"],
        "confidence_threshold": 0.75
      },
      {
        "description": "Synthesize a step-by-step conceptual guide describing what would be needed to achieve the goal, without proposing or performing code changes. Do not stop until the guidance is clear, complete, and actionable in principle.",
        "required_tools": [],
        "confidence_threshold": 0.90
      }
    ]
  },

  "ORIENT_REPO": {
    "TRIVIAL": [
      {
        "description": "Explain common repository structures and architectural patterns relevant to the question without inspecting the actual codebase. Do not stop until the user has a clear general mental model.",
        "required_tools": [],
        "confidence_threshold": 0.85
      }
    ],
    "NON_TRIVIAL": [
      {
        "description": "Identify the major structural areas of the repository by examining top-level directories and their intended roles. Do not stop until all primary modules and boundaries are identified.",
        "required_tools": ["list_dir"],
        "confidence_threshold": 0.85
      },
      {
        "description": "Determine the primary responsibilities of major modules or subsystems and how they interact. Do not stop until each module’s role in the system is clearly defined.",
        "required_tools": ["parse_code"],
        "confidence_threshold": 0.80
      },
      {
        "description": "Identify key entry points, configuration files, and shared dependencies that define how the system operates at a high level. Do not stop until the system’s execution model is understood.",
        "required_tools": ["codebase_search", "parse_code"],
        "confidence_threshold": 0.75
      },
      {
        "description": "Synthesize a high-level architectural overview that explains the structure, responsibilities, and interaction patterns of the repository. Do not stop until the overview provides a coherent mental model of the system.",
        "required_tools": [],
        "confidence_threshold": 0.90
      }
    ]
  }
}



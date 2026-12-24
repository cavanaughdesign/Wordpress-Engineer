#!/usr/bin/env python3
"""
Idempotent seeder for WordPress 6.7 - 7.2 release notes and modern developer API
patterns into the WordPress Engineer RAG knowledgebase (data/wp_knowledge.db).
"""

import asyncio
import os
import sys
from pathlib import Path
from typing import Dict, List, Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.rag_database import RAGDatabase

DEFAULT_DB_PATH = str(REPO_ROOT / "data" / "wp_knowledge.db")

DOCUMENTS: List[Dict[str, Any]] = [
    {
        "title": "WordPress 6.7 (Rollins) Release Highlights",
        "category": "release-notes",
        "tags": ["wp-6.7", "rollins", "twenty-twenty-five", "font-library", "avif", "heic"],
        "source": "https://releases.sh/wordpress",
        "content": (
            "Released November 2024. Introduced Twenty Twenty-Five default theme, "
            "Zoom Out editing mode, Font Library with fluid typography presets, "
            "no-code UI for Block Bindings to custom fields, and native HEIC/AVIF "
            "upload support with automatic conversion."
        ),
    },
    {
        "title": "WordPress 6.8 (Cecil) Release Highlights",
        "category": "release-notes",
        "tags": ["wp-6.8", "cecil", "speculative-loading", "bcrypt", "wp-query"],
        "source": "https://releases.sh/wordpress",
        "content": (
            "Released April 2025. Added native Speculative Loading (prefetch/prerender) "
            "for faster perceived navigation, upgraded password hashing to bcrypt by default, "
            "restructured the Style Book, optimized WP_Query cache keys, and delivered 100+ "
            "accessibility improvements."
        ),
    },
    {
        "title": "WordPress 6.9 (Gene) Release Highlights",
        "category": "release-notes",
        "tags": ["wp-6.9", "gene", "core-blocks", "accordion", "term-query", "abilities-api"],
        "source": "https://releases.sh/wordpress",
        "content": (
            "Released December 2025. Added six new core blocks (Accordion, Term Query, "
            "Time to Read, Math, Comment Count, Comment Link), editorial Notes for collaboration, "
            "and foundational work for the Abilities API and AI experiment plugins."
        ),
    },
    {
        "title": "WordPress 7.0 (Armstrong) Release Highlights",
        "category": "release-notes",
        "tags": ["wp-7.0", "armstrong", "abilities-api", "ai-client", "rtc", "php-7.4"],
        "source": "https://developer.wordpress.org/news/category/updates/",
        "content": (
            "Released May 2026. Shipped core AI Client & Connectors API, the standardized "
            "Abilities API registry for automation and MCP/AI agents, early Real-Time "
            "Collaboration (RTC), redesigned admin with global Command Palette, color-coded "
            "Visual Revisions diffs, and set PHP 7.4 as strict minimum (PHP 8.3+ recommended)."
        ),
    },
    {
        "title": "WordPress 7.1 (Mary Lou) Release Highlights",
        "category": "release-notes",
        "tags": ["wp-7.1", "mary-lou", "responsive-styles", "svg-icons", "iframed-editor"],
        "source": "https://developer.wordpress.org/news/category/updates/",
        "content": (
            "Released August 2026. Introduced responsive block styles/states, public SVG "
            "Icon Registration API, always-iframed post editor canvas, and enhanced "
            "client-side media processing prior to server upload."
        ),
    },
    {
        "title": "WordPress 7.2 (Vince) Release Highlights",
        "category": "release-notes",
        "tags": ["wp-7.2", "vince", "secrets-api", "interactivity-api", "dataviews", "ipsum"],
        "source": "https://developer.wordpress.org/news/category/updates/",
        "content": (
            "Released December 2026. Introduced the Secrets API, native SVG admin bar/menu "
            "icons, Interactivity API updates (data-wp-html, navigation states, unique directive "
            "IDs), server-side core entity actions/fields, removal of Emotion from "
            "@wordpress/components, mature DataViews/DataForms, and the default theme Ipsum."
        ),
    },
]

SNIPPETS: List[Dict[str, Any]] = [
    {
        "title": "Abilities API Registration Pattern (WP 7.0+)",
        "language": "php",
        "tags": ["wp-7.0", "abilities-api", "mcp", "ai"],
        "description": "Register a typed, permission-checked WordPress Ability for REST and MCP/AI agents.",
        "code": (
            "<?php\n"
            "add_action( 'abilities_api_init', function () {\n"
            "    wp_register_ability( 'my-plugin/sync-posts', array(\n"
            "        'label'       => __( 'Sync Posts', 'my-plugin' ),\n"
            "        'description' => __( 'Triggers a post synchronization job.', 'my-plugin' ),\n"
            "        'input_schema' => array(\n"
            "            'type'       => 'object',\n"
            "            'properties' => array(\n"
            "                'limit' => array( 'type' => 'integer', 'default' => 20 ),\n"
            "            ),\n"
            "        ),\n"
            "        'execute_callback'    => function ( array $input ) {\n"
            "            return array( 'synced' => absint( $input['limit'] ?? 20 ) );\n"
            "        },\n"
            "        'permission_callback' => function () {\n"
            "            return current_user_can( 'edit_posts' );\n"
            "        },\n"
            "    ) );\n"
            "} );\n"
        ),
    },
    {
        "title": "Interactivity API Reactive Block Pattern (WP 6.5–7.2)",
        "language": "javascript",
        "tags": ["wp-7.2", "interactivity-api", "blocks", "data-wp-html"],
        "description": "Define a store using @wordpress/interactivity with reactive state and actions.",
        "code": (
            "import { store, getContext } from '@wordpress/interactivity';\n\n"
            "store( 'my-plugin/toggle', {\n"
            "    actions: {\n"
            "        toggle() {\n"
            "            const ctx = getContext();\n"
            "            ctx.isOpen = ! ctx.isOpen;\n"
            "        },\n"
            "    },\n"
            "} );\n"
        ),
    },
    {
        "title": "Block Bindings API Custom Source (WP 6.5–7.2)",
        "language": "php",
        "tags": ["wp-6.7", "wp-7.2", "block-bindings", "dynamic-content"],
        "description": "Register a custom Block Bindings source decoupled from block HTML markup.",
        "code": (
            "<?php\n"
            "add_action( 'init', function () {\n"
            "    register_block_bindings_source( 'my-plugin/meta-source', array(\n"
            "        'label'              => __( 'Custom Meta Source', 'my-plugin' ),\n"
            "        'get_value_callback' => function ( array $source_args, $block_instance ) {\n"
            "            $post_id = $block_instance->context['postId'] ?? get_the_ID();\n"
            "            $key     = sanitize_key( $source_args['key'] ?? '' );\n"
            "            return $key ? get_post_meta( $post_id, $key, true ) : null;\n"
            "        },\n"
            "        'uses_context'       => array( 'postId' ),\n"
            "    ) );\n"
            "} );\n"
        ),
    },
    {
        "title": "SVG Icon Registration API (WP 7.1+)",
        "language": "php",
        "tags": ["wp-7.1", "wp-7.2", "svg-icons", "admin-icons"],
        "description": "Register a custom SVG icon for use in blocks, menus, and admin bar.",
        "code": (
            "<?php\n"
            "add_action( 'init', function () {\n"
            "    if ( function_exists( 'wp_register_icon' ) ) {\n"
            "        wp_register_icon( 'my-plugin/brand', array(\n"
            "            'label' => __( 'Brand Mark', 'my-plugin' ),\n"
            "            'svg'   => '<svg viewBox=\"0 0 24 24\" xmlns=\"http://www.w3.org/2000/svg\"><circle cx=\"12\" cy=\"12\" r=\"9\"/></svg>',\n"
            "        ) );\n"
            "    }\n"
            "} );\n"
        ),
    },
    {
        "title": "Secrets API Integration Wrapper (WP 7.2+)",
        "language": "php",
        "tags": ["wp-7.2", "secrets-api", "security"],
        "description": "Safely fetch and store plugin API keys using the WP 7.2 Secrets API.",
        "code": (
            "<?php\n"
            "function my_plugin_get_api_key( string $key_name ): string {\n"
            "    if ( function_exists( 'wp_get_secret' ) ) {\n"
            "        $secret = wp_get_secret( $key_name );\n"
            "        if ( is_string( $secret ) && '' !== $secret ) {\n"
            "            return $secret;\n"
            "        }\n"
            "    }\n"
            "    $env_val = getenv( strtoupper( $key_name ) );\n"
            "    return is_string( $env_val ) ? $env_val : '';\n"
            "}\n"
        ),
    },
]


async def seed_database(db_path: str = DEFAULT_DB_PATH) -> Dict[str, int]:
    """Seed WP 6.7-7.2 docs and code snippets idempotently."""
    db = RAGDatabase(db_path)
    cur = db.conn.cursor()

    docs_added = 0
    for doc in DOCUMENTS:
        cur.execute("SELECT 1 FROM documents WHERE title = ? LIMIT 1", (doc["title"],))
        if cur.fetchone():
            continue
        res = await db.add_document(
            title=doc["title"],
            content=doc["content"],
            category=doc["category"],
            tags=doc["tags"],
            source=doc["source"],
        )
        if res.get("status") == "success":
            docs_added += 1

    snippets_added = 0
    for snip in SNIPPETS:
        cur.execute("SELECT 1 FROM code_snippets WHERE title = ? LIMIT 1", (snip["title"],))
        if cur.fetchone():
            continue
        res = await db.add_code_snippet(
            title=snip["title"],
            code=snip["code"],
            language=snip["language"],
            description=snip["description"],
            tags=snip["tags"],
        )
        if res.get("status") == "success":
            snippets_added += 1

    db.conn.close()
    return {"documents_added": docs_added, "snippets_added": snippets_added}


if __name__ == "__main__":
    target = os.environ.get("RAG_DB_PATH", DEFAULT_DB_PATH)
    summary = asyncio.run(seed_database(target))
    print(f"Seeded {target}: {summary}")

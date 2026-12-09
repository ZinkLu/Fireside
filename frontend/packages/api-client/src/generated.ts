export interface paths {
    "/api/v1/agent-loops": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Agent Loops
         * @description List available loops and their readiness.
         */
        get: operations["agent_loops_list"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/agent-templates": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Templates
         * @description List effective role templates.
         */
        get: operations["agent_templates_list"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/agent-templates/{role}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Update Template */
        put: operations["agent_templates_update"];
        post?: never;
        /** Reset Template */
        delete: operations["agent_templates_reset"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/agent-traces/{trace_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Trace */
        get: operations["agents_trace"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/authoring/capabilities": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Capabilities */
        get: operations["authoring_capabilities"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/authoring/proposals/{proposal_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Proposal */
        get: operations["authoring_proposals_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Update Proposal */
        patch: operations["authoring_proposals_update"];
        trace?: never;
    };
    "/api/v1/authoring/proposals/{proposal_id}/apply": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Apply Proposal */
        post: operations["authoring_proposals_apply"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/authoring/proposals/{proposal_id}/reject": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Reject Proposal */
        post: operations["authoring_proposals_reject"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/authoring/sessions/{session_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Session Detail */
        get: operations["authoring_sessions_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/authoring/sessions/{session_id}/messages": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Send Message */
        post: operations["authoring_messages_create"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/doctor": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Doctor */
        get: operations["health_doctor"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/entities/{entity_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Entity */
        get: operations["entities_get"];
        put?: never;
        post?: never;
        /** Delete Entity */
        delete: operations["entities_delete"];
        options?: never;
        head?: never;
        /** Update Entity */
        patch: operations["entities_update"];
        trace?: never;
    };
    "/api/v1/games": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Games */
        get: operations["games_list"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Game */
        get: operations["games_get"];
        put?: never;
        post?: never;
        /** Delete Game */
        delete: operations["games_delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/agent-traces": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Traces */
        get: operations["agents_traces"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/book": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Module Book */
        get: operations["games_book"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/calculate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Calculate
         * @description Evaluate a deterministic calculation.
         */
        post: operations["games_calculate"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/call": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Call On */
        post: operations["games_call"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/continue": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Resume
         * @description Resume or retry eligible AI work without passing a human speaker or reading queued beats.
         */
        post: operations["games_continue"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/director-requests": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Request Director
         * @description Ask the backstage Director to refresh the brief; with a human GM its brief is advice only.
         */
        post: operations["games_request_director"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/end": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** End Game */
        post: operations["games_end"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/events": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Events */
        get: operations["games_events"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/gm-notes": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Save Gm Notes
         * @description Save the GM's scratchpad. The director brief belongs to the backstage Director and is read-only here.
         */
        put: operations["games_gm_notes"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/gm-persona": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Save Gm Persona
         * @description Set the persona shared by the front-stage GM and the backstage Director.
         */
        put: operations["games_gm_persona"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/gm-rolls": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Gm Roll */
        post: operations["games_gm_roll"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/invites": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Invites */
        get: operations["access_invites"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/narration": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Narrate */
        post: operations["games_narrate"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/npc-lines": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Npc Line */
        post: operations["games_npc_line"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/pace": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Set Pace */
        post: operations["games_pace"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/pass": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Pass Turn
         * @description Pass only the caller's speaking opportunity, then let whoever holds the floor next act.
         */
        post: operations["games_pass"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/posts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Post */
        post: operations["games_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/reading-cursor": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Commit Reading Cursor
         * @description Commit this authenticated viewer's progress through a visible story event.
         */
        put: operations["games_reading_cursor_commit"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/recap": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Recap
         * @description Return viewer-scoped full-history recap statistics for a game.
         */
        get: operations["games_recap"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/reveals": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Reveal */
        post: operations["games_reveal"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/roll-requests": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Request Roll */
        post: operations["games_request_roll"];
        /**
         * Cancel Roll
         * @description Cancel the roll request at the front of the floor queue; whoever holds the floor next then acts.
         */
        delete: operations["games_cancel_roll"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/rolls": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Roll */
        post: operations["games_roll"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/rules/read": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Rules Read
         * @description Read a document in the bound rules.
         */
        get: operations["games_rules_read"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/rules/search": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Rules Search
         * @description Search the bound rules.
         */
        get: operations["games_rules_search"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/scene": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Set Scene */
        post: operations["games_scene"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/seats/{seat_id}/invites": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Create Invite */
        post: operations["access_invite"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/seats/{seat_id}/model": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Set Model */
        put: operations["games_seat_model"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/seats/{seat_id}/note": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Write Seat Note */
        put: operations["games_seat_note"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/seats/{seat_id}/occupant": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Assign Seat
         * @description Assign a single controller to this seat.
         */
        put: operations["games_assign"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/state": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Set State */
        post: operations["games_state"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/transcript": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Transcript
         * @description Export the complete viewer-scoped Markdown transcript as a downloadable attachment.
         */
        get: operations["games_transcript"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/whispers": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Whisper
         * @description Send a private message to the target seat. Private messages never advance the main stage.
         */
        post: operations["games_whisper"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/world-documents": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Search World Documents */
        get: operations["game_search_world"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/games/{game_id}/world-documents/{snapshot_id}/{document_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Read World Document */
        get: operations["game_read_world"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/health": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Health */
        get: operations["health_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/invites/{invite_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Revoke */
        delete: operations["access_invite_delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/invites/{token}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Preview Invite */
        get: operations["access_invite_preview"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/invites/{token}/claim": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Claim */
        post: operations["access_claim"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/me": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Me */
        get: operations["access_me"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/media": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Upload Global Media */
        post: operations["media_upload_global"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/media/{asset_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Media */
        get: operations["media_get"];
        put?: never;
        post?: never;
        /** Delete Media */
        delete: operations["media_delete"];
        options?: never;
        head?: never;
        /** Update Media */
        patch: operations["media_update"];
        trace?: never;
    };
    "/api/v1/media/{asset_id}/content": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Media Content
         * @description Download the stored original with owner credentials.
         */
        get: operations["media_content"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/media/{asset_id}/references": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Media References */
        get: operations["media_references"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/media/gc": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Media Gc */
        post: operations["media_gc"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/media/img/{key}/{variant}.webp": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Media Image
         * @description Serve a fixed WebP rendition of an image by content digest, without credentials.
         *
         *     The digest acts as the capability: it leaves the server only in owner media payloads and in payloads filtered
         *     for their audience. Variants are thumb, medium, wide and the face and stage boxes projected for this digest.
         *     Originals are never served here.
         */
        get: operations["media_image"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/models": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Models */
        get: operations["settings_models"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/module-versions/{version_id}/games": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Open Game */
        post: operations["play_open"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/module-versions/{version_id}/lobby": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Lobby
         * @description Present public character summaries before a game starts.
         */
        get: operations["play_lobby"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/module-versions/{version_id}/package": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Export Package */
        get: operations["modules_export_package"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/modules": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Modules */
        get: operations["modules_list"];
        put?: never;
        /** Create Module */
        post: operations["modules_create"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/modules/{module_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Module */
        get: operations["modules_get"];
        put?: never;
        post?: never;
        /** Delete Module */
        delete: operations["modules_delete"];
        options?: never;
        head?: never;
        /** Update Module */
        patch: operations["modules_update"];
        trace?: never;
    };
    "/api/v1/modules/{module_id}/authoring/generate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Generate For Module */
        post: operations["authoring_module_generate"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/modules/{module_id}/authoring/proposals": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Module Proposals */
        get: operations["authoring_module_proposals_list"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/modules/{module_id}/authoring/sessions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Module Sessions */
        get: operations["authoring_module_sessions_list"];
        put?: never;
        /** Create Module Session */
        post: operations["authoring_module_sessions_create"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/modules/{module_id}/front-page": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Preview Front Page */
        get: operations["module_preview_front_page"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/modules/{module_id}/references": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Reference Document */
        post: operations["module_reference_document"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/modules/{module_id}/references/{document_id}/restore": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Restore Document */
        post: operations["module_restore_source"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/modules/{module_id}/resources": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Module Resources */
        get: operations["module_world_resources"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/modules/{module_id}/resources/{snapshot_id}/{document_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Source Document */
        get: operations["module_source_document"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/modules/{module_id}/versions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Versions */
        get: operations["modules_versions"];
        put?: never;
        /**
         * Save Version
         * @description Freeze the current content and bound rules.
         */
        post: operations["modules_save_version"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/modules/import": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Import Package */
        post: operations["modules_import_package"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/play/library": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Library */
        get: operations["play_library"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/play/samples/{name}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Install Sample */
        post: operations["play_install_sample"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/rules": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Rules */
        get: operations["rules_list"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/rules/{system}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Rule */
        get: operations["rules_get"];
        /** Save Rule */
        put: operations["rules_update"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/rules/{system}/ai-test": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Ai Test Rule */
        post: operations["rules_ai_test"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/rules/{system}/calculate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Calculate Rule */
        post: operations["rules_calculate"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/rules/import": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Import Rule Folder */
        post: operations["rules_import"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/settings/agent-loop": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Put Agent Loop
         * @description Save the global tool loop.
         */
        put: operations["settings_agent_loop_update"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/settings/model-catalog": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Model Catalog
         * @description Return cached catalog metadata.
         */
        get: operations["settings_model_catalog"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/settings/model-catalog/refresh": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Refresh Model Catalog
         * @description Refresh the catalog from its configured source.
         */
        post: operations["settings_model_catalog_refresh"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/settings/model-defaults": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Model Defaults
         * @description Read the effective and configured model defaults.
         */
        get: operations["settings_model_defaults"];
        /** Put Model Defaults */
        put: operations["settings_model_defaults_update"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/settings/policy": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Policy */
        get: operations["settings_policy"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/settings/preferences": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Preferences */
        get: operations["settings_preferences"];
        /** Put Preferences */
        put: operations["settings_preferences_update"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/settings/providers": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Providers */
        get: operations["settings_providers"];
        /**
         * Put Providers
         * @description Persist updated provider settings.
         */
        put: operations["settings_providers_update"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/settings/providers/{name}/test": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Test Provider */
        post: operations["settings_providers_test"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/usage": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Usage */
        get: operations["settings_usage"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/worlds": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Worlds */
        get: operations["worlds_list"];
        put?: never;
        /** Create World */
        post: operations["worlds_create"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/worlds/{world_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get World */
        get: operations["worlds_get"];
        put?: never;
        post?: never;
        /** Delete World */
        delete: operations["worlds_delete"];
        options?: never;
        head?: never;
        /** Update World */
        patch: operations["worlds_update"];
        trace?: never;
    };
    "/api/v1/worlds/{world_id}/authoring/generate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Generate */
        post: operations["authoring_generate"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/worlds/{world_id}/authoring/proposals": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Proposals */
        get: operations["authoring_proposals_list"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/worlds/{world_id}/authoring/sessions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Sessions */
        get: operations["authoring_sessions_list"];
        put?: never;
        /** Create Session */
        post: operations["authoring_sessions_create"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/worlds/{world_id}/document-directory": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Document Directory */
        get: operations["worlds_document_directory"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/worlds/{world_id}/document-search": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Document Search */
        get: operations["worlds_document_search"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/worlds/{world_id}/entities": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Entities */
        get: operations["worlds_entities"];
        put?: never;
        /** Create Entity */
        post: operations["worlds_entities_create"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/worlds/{world_id}/entries/markdown": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Commit Markdown Import */
        post: operations["markdown_import_commit"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/worlds/{world_id}/entries/markdown.zip": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Export Markdown */
        get: operations["markdown_export"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/worlds/{world_id}/entries/markdown/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Preview Markdown Import */
        post: operations["markdown_import_preview"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/worlds/{world_id}/fork": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Fork World */
        post: operations["worlds_fork"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/worlds/{world_id}/knowledge-preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Knowledge Preview */
        get: operations["worlds_knowledge_preview"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/worlds/{world_id}/media": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Media */
        get: operations["media_list"];
        put?: never;
        /** Upload World Media */
        post: operations["media_upload"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /**
         * AgentLoopDto
         * @description Registered runtime and its current availability.
         */
        AgentLoopDto: {
            /**
             * Active
             * @description Whether this is the global tool loop
             * @default false
             */
            active: boolean;
            /**
             * Auth
             * @description Credential source
             */
            auth?: ("gateway" | "api_key" | "login") | null;
            /**
             * Available
             * @description Built in
             */
            available: boolean;
            /** Description */
            description: string;
            /**
             * Detail
             * @description Provider status
             * @default
             */
            detail: string;
            /**
             * Name
             * @constant
             */
            name: "pydantic_ai";
            /**
             * Ready
             * @description Current model availability, or null if unknown
             */
            ready?: boolean | null;
            /** Title */
            title: string;
        };
        /**
         * AgentLoopSetting
         * @description Global agent loop setting.
         */
        AgentLoopSetting: {
            /**
             * Loop
             * @constant
             */
            loop: "pydantic_ai";
        };
        /** AgentTemplateDto */
        AgentTemplateDto: {
            harness: components["schemas"]["HarnessSettings"];
            /**
             * Loop
             * @description Tool loop, or the global configuration
             */
            loop?: "pydantic_ai" | null;
            /** Model */
            model: string | null;
            /**
             * Role
             * @enum {string}
             */
            role: "gm" | "player" | "npc" | "authoring_assistant";
            /** System Prompt */
            system_prompt: string;
            /** Updated At */
            updated_at?: string | null;
            /** Version */
            version: number;
        };
        /**
         * AgentTemplateIn
         * @description Editable defaults for an agent role.
         */
        AgentTemplateIn: {
            harness?: components["schemas"]["HarnessSettingsIn"] | null;
            /**
             * Loop
             * @description Tool loop, or null to use the global configuration
             */
            loop?: string | null;
            /** Model */
            model?: string | null;
            /** System Prompt */
            system_prompt?: string | null;
        };
        /** AgentTraceDto */
        AgentTraceDto: {
            /**
             * Cost Unknown
             * @description Pricing unavailable
             * @default false
             */
            cost_unknown: boolean;
            /**
             * Cost Usd Micros
             * @default 0
             */
            cost_usd_micros: number;
            /**
             * Ended At
             * Format: date-time
             */
            ended_at: string;
            /** Error */
            error?: string | null;
            /** Game Id */
            game_id?: string | null;
            /** Id */
            id: string;
            /**
             * Loop
             * @description Tool loop used for this call
             */
            loop?: string | null;
            /**
             * Messages
             * @description Model message history, subject to trace retention settings
             */
            messages?: {
                [key: string]: unknown;
            }[] | null;
            /**
             * Model
             * @description Model reported by the provider
             */
            model?: string | null;
            /**
             * Outcome
             * @enum {string}
             */
            outcome: "ok" | "failed" | "cancelled";
            /** Output */
            output?: {
                [key: string]: unknown;
            } | null;
            /** Purpose */
            purpose: string;
            /**
             * Requested Model
             * @description Requested model, or null for automatic selection
             */
            requested_model?: string | null;
            /**
             * Requests
             * @default 0
             */
            requests: number;
            /**
             * Role
             * @enum {string}
             */
            role: "gm" | "player" | "npc" | "authoring_assistant";
            /** Seat Id */
            seat_id?: string | null;
            /**
             * Started At
             * Format: date-time
             */
            started_at: string;
            /**
             * Tokens In
             * @default 0
             */
            tokens_in: number;
            /**
             * Tokens Out
             * @default 0
             */
            tokens_out: number;
            /** Tool Calls */
            tool_calls?: components["schemas"]["ToolCallDto"][];
        };
        /** AgentTraceSummaryDto */
        AgentTraceSummaryDto: {
            /**
             * Cost Unknown
             * @description Pricing unavailable
             * @default false
             */
            cost_unknown: boolean;
            /**
             * Cost Usd Micros
             * @default 0
             */
            cost_usd_micros: number;
            /**
             * Ended At
             * Format: date-time
             */
            ended_at: string;
            /** Error */
            error?: string | null;
            /** Game Id */
            game_id?: string | null;
            /** Id */
            id: string;
            /**
             * Loop
             * @description Tool loop used for this call
             */
            loop?: string | null;
            /**
             * Model
             * @description Model reported by the provider
             */
            model?: string | null;
            /**
             * Outcome
             * @enum {string}
             */
            outcome: "ok" | "failed" | "cancelled";
            /** Purpose */
            purpose: string;
            /**
             * Requested Model
             * @description Requested model, or null for automatic selection
             */
            requested_model?: string | null;
            /**
             * Requests
             * @default 0
             */
            requests: number;
            /**
             * Role
             * @enum {string}
             */
            role: "gm" | "player" | "npc" | "authoring_assistant";
            /** Seat Id */
            seat_id?: string | null;
            /**
             * Started At
             * Format: date-time
             */
            started_at: string;
            /**
             * Tokens In
             * @default 0
             */
            tokens_in: number;
            /**
             * Tokens Out
             * @default 0
             */
            tokens_out: number;
            /** Tool Calls */
            tool_calls?: components["schemas"]["ToolCallDto"][];
        };
        /** ApplyIn */
        ApplyIn: {
            /** Expected Revision */
            expected_revision?: number | null;
            /** Operation Indexes */
            operation_indexes?: number[] | null;
            /** Resolutions */
            resolutions?: components["schemas"]["OperationResolution"][] | null;
        };
        /** AuthoringMessage */
        AuthoringMessage: {
            /**
             * Citations
             * @default []
             */
            citations: components["schemas"]["Citation"][];
            /** Content */
            content: string;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Id */
            id: string;
            /** Proposal Id */
            proposal_id?: string | null;
            /**
             * Role
             * @enum {string}
             */
            role: "user" | "assistant";
            /** Session Id */
            session_id: string;
            target?: components["schemas"]["AuthoringTarget"] | null;
        };
        /** AuthoringMessageIn */
        AuthoringMessageIn: {
            /** Content */
            content: string;
            /** Entity Id */
            entity_id?: string | null;
            /**
             * Mode
             * @default edit
             * @enum {string}
             */
            mode: "ask" | "edit";
            /**
             * Search Query
             * @default
             */
            search_query: string;
            /**
             * Selected Text
             * @default
             */
            selected_text: string;
            /**
             * Web Search
             * @default false
             */
            web_search: boolean;
        };
        /** AuthoringSession */
        AuthoringSession: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Id */
            id: string;
            /** Module Id */
            module_id?: string | null;
            /** Title */
            title: string;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
            /** World Id */
            world_id: string;
        };
        /**
         * AuthoringTarget
         * @description Capture the target at submission so navigation cannot retarget a reply.
         */
        AuthoringTarget: {
            /** Entity Id */
            entity_id?: string | null;
            /** Module Id */
            module_id?: string | null;
            /** Name */
            name: string;
            /** Revision */
            revision: string;
            /**
             * Selected Text
             * @default
             */
            selected_text: string;
            /** World Id */
            world_id: string;
        };
        /** BeforeState */
        BeforeState: {
            /** Aliases */
            aliases?: string[] | null;
            /** Attributes */
            attributes?: {
                [key: string]: components["schemas"]["JsonValue"];
            } | null;
            /** Body Markdown */
            body_markdown?: string | null;
            /** Description */
            description?: string | null;
            /** Doc Type */
            doc_type?: string | null;
            /** File Tree */
            file_tree?: components["schemas"]["TreeNode"][] | null;
            /** Name */
            name?: string | null;
            /** Summary */
            summary?: string | null;
        };
        /** Body_media_upload */
        Body_media_upload: {
            /** File */
            file: string;
            /** Role */
            role?: string | null;
            /** Title */
            title?: string | null;
        };
        /** Body_media_upload_global */
        Body_media_upload_global: {
            /** File */
            file: string;
            /**
             * Role
             * @description Global assets for profile images
             * @default portrait
             */
            role: string;
            /** Title */
            title?: string | null;
        };
        /** Body_modules_import_package */
        Body_modules_import_package: {
            /** File */
            file: string;
        };
        /** Body_rules_import */
        Body_rules_import: {
            /** File */
            file: string;
        };
        /** BookEntryOut */
        BookEntryOut: {
            /** Aliases */
            aliases: string[];
            /** Attributes */
            attributes: {
                [key: string]: components["schemas"]["JsonValue"];
            };
            /** Body Markdown */
            body_markdown: string;
            /** Doc Type */
            doc_type: string;
            /**
             * Has Avatar
             * @default false
             */
            has_avatar: boolean;
            /**
             * Has Image
             * @default false
             */
            has_image: boolean;
            /** Id */
            id: string;
            /** Name */
            name: string;
            /** Summary */
            summary: string;
        };
        /** CalculateIn */
        CalculateIn: {
            /** Client Key */
            client_key: string;
            /** Code */
            code: string;
            /**
             * Reason
             * @default
             */
            reason: string;
            /**
             * Secret
             * @default true
             */
            secret: boolean;
        };
        /** CallIn */
        CallIn: {
            /** Seat Ids */
            seat_ids: string[];
        };
        /** Capabilities */
        Capabilities: {
            web_search: components["schemas"]["SearchCapabilities"];
        };
        /**
         * CharacterMeta
         * @description Structured fields of the system-special `character` document type.
         */
        CharacterMeta: {
            /** Seat */
            seat?: ("player" | "npc") | null;
        };
        /** Citation */
        Citation: {
            /** Excerpt */
            excerpt: string;
            /** Id */
            id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "world" | "module" | "entity" | "web";
            /** Label */
            label: string;
            /** Url */
            url?: string | null;
        };
        /** ClaimIn */
        ClaimIn: {
            /** Display Name */
            display_name: string;
        };
        /** ClaimOut */
        ClaimOut: {
            /** Game Id */
            game_id: string;
            principal: components["schemas"]["Principal"];
            /** Seat Id */
            seat_id: string;
            /** Token */
            token: string;
        };
        /** DirectorRequestIn */
        DirectorRequestIn: {
            /** Client Key */
            client_key?: string | null;
            /** Instruction */
            instruction: string;
        };
        /** DocumentDirectoryEntry */
        DocumentDirectoryEntry: {
            /** Aliases */
            aliases: string[];
            /** Avatar Ref */
            avatar_ref?: string | null;
            /** Doc Type */
            doc_type: string;
            /** Id */
            id: string;
            meta?: components["schemas"]["CharacterMeta"] | null;
            /** Name */
            name: string;
            source: components["schemas"]["DocumentSource"] | null;
        };
        /** DocumentSearchHit */
        DocumentSearchHit: {
            /** Excerpt */
            excerpt: string;
            /** Id */
            id: string;
        };
        /** DocumentSource */
        DocumentSource: {
            /** Document Id */
            document_id: string;
            /**
             * Overridden
             * @default false
             */
            overridden: boolean;
            /** Snapshot Id */
            snapshot_id: string;
        };
        /**
         * DocumentState
         * @description Live attributes of an unseated document that has runtime state at this table.
         */
        DocumentState: {
            /** Doc Key */
            doc_key: string;
            /** Name */
            name: string;
            /** State */
            state: components["schemas"]["StateItem"][];
        };
        /** DocumentTypeSchema */
        DocumentTypeSchema: {
            /**
             * Aliases
             * @default []
             */
            aliases: string[];
            /**
             * Body Template
             * @default
             */
            body_template: string;
            /**
             * Default Folder
             * @default
             */
            default_folder: string;
            /**
             * Description
             * @default
             */
            description: string;
            /**
             * From Rule
             * @default false
             */
            from_rule: boolean;
            /**
             * Icon
             * @default file
             */
            icon: string;
            /** Key */
            key: string;
            /** Label */
            label: string;
            /**
             * Properties
             * @default []
             */
            properties: components["schemas"]["PropertySchema"][];
        };
        /** EntityIn */
        EntityIn: {
            /**
             * Aliases
             * @default []
             */
            aliases: string[];
            /** Attributes */
            attributes?: {
                [key: string]: components["schemas"]["JsonValue"];
            };
            /** Avatar Ref */
            avatar_ref?: string | null;
            /**
             * Doc Type
             * @default text
             */
            doc_type: string;
            meta?: components["schemas"]["CharacterMeta"] | null;
            /** Name */
            name: string;
            /** Parent Id */
            parent_id?: string | null;
            /**
             * Summary
             * @default
             */
            summary: string;
        };
        /** EntityOut */
        EntityOut: {
            /** Aliases */
            aliases: string[];
            /** Attributes */
            attributes: {
                [key: string]: components["schemas"]["JsonValue"];
            };
            /** Avatar Ref */
            avatar_ref: string | null;
            /** Body Markdown */
            body_markdown: string;
            /** Container Id */
            container_id: string;
            /** Doc Type */
            doc_type: string;
            /** Fingerprint */
            fingerprint: string;
            /** Id */
            id: string;
            /** Images */
            images?: {
                [key: string]: components["schemas"]["ImageView"];
            };
            meta?: components["schemas"]["CharacterMeta"] | null;
            /** Name */
            name: string;
            source?: components["schemas"]["DocumentSource"] | null;
            /** Summary */
            summary: string;
        };
        /** EntityPatch */
        EntityPatch: {
            /** Aliases */
            aliases?: string[] | null;
            /** Attributes */
            attributes?: {
                [key: string]: components["schemas"]["JsonValue"];
            } | null;
            /** Avatar Ref */
            avatar_ref?: string | null;
            /**
             * Clear Avatar
             * @default false
             */
            clear_avatar: boolean;
            /**
             * Clear Meta
             * @default false
             */
            clear_meta: boolean;
            /** Doc Type */
            doc_type?: string | null;
            /** Expected Fingerprint */
            expected_fingerprint?: string | null;
            meta?: components["schemas"]["CharacterMeta"] | null;
            /** Name */
            name?: string | null;
            /** Summary */
            summary?: string | null;
        };
        /** EntryPlanOut */
        EntryPlanOut: {
            /** Existing Id */
            existing_id: string | null;
            /** Filename */
            filename: string;
            /** Name */
            name: string;
        };
        /**
         * ErrorCode
         * @enum {string}
         */
        ErrorCode: "E_VALIDATION" | "E_NOT_FOUND" | "E_VISIBILITY_DENIED" | "E_AUTH_REQUIRED" | "E_IMMUTABLE" | "E_AUTHORING_CONFLICT" | "E_GAME_NOT_ACTIVE" | "E_NOT_YOUR_TURN" | "E_SEAT_IN_USE" | "E_MODULE_IN_USE" | "E_PROVIDER_UNAVAILABLE" | "E_PROVIDER_REJECTED" | "E_MODEL_OUTPUT_INVALID" | "E_BUDGET_EXCEEDED" | "E_INTERRUPTED" | "E_CANCELLED" | "E_STORAGE_LOCKED" | "E_PAYLOAD_TOO_LARGE" | "E_MEDIA_UNSUPPORTED" | "E_MEDIA_IN_USE" | "E_MEDIA_POLICY" | "E_MEDIA_CONTENT_MISSING" | "E_INTERNAL";
        /** EventDetail */
        EventDetail: {
            /**
             * Beats
             * @default []
             */
            beats: string[];
            /** Doc */
            doc?: string | null;
            /** Image */
            image?: string | null;
            /** Knowledge Title */
            knowledge_title?: string | null;
            /** Mechanics */
            mechanics?: {
                [key: string]: components["schemas"]["JsonValue"];
            };
            roll?: components["schemas"]["RollOutcome"] | null;
            /** Scene Time */
            scene_time?: string | null;
            /** Scene Title */
            scene_title?: string | null;
            /**
             * Shared
             * @default []
             */
            shared: string[];
            state?: components["schemas"]["StateChange"] | null;
            /**
             * Voice
             * @default
             */
            voice: string;
            /** Whisper Seat Id */
            whisper_seat_id?: string | null;
        };
        /** EventPage */
        EventPage: {
            /** Events */
            events: components["schemas"]["GameEvent"][];
            /** Has More */
            has_more: boolean;
            /** Last Read Seq */
            last_read_seq: number;
            /** Unread Count */
            unread_count: number;
        };
        /** EventVisibility */
        EventVisibility: {
            /**
             * Kind
             * @enum {string}
             */
            kind: "scene" | "seats" | "gm_only" | "ooc";
            /**
             * Seat Ids
             * @default []
             */
            seat_ids: string[];
        };
        /**
         * FaceFocus
         * @description The square that small avatars show, in the pixel coordinates of the stored original.
         */
        FaceFocus: {
            /**
             * S
             * @description Side length
             */
            s: number;
            /**
             * X
             * @description Left edge
             */
            x: number;
            /**
             * Y
             * @description Top edge
             */
            y: number;
        };
        /** ForkIn */
        ForkIn: {
            /**
             * Name
             * @default
             */
            name: string;
        };
        /**
         * GameDetail
         * @description Game state visible to this viewer and its current worker status.
         */
        GameDetail: {
            /** Busy */
            busy: boolean;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Error */
            error: string | null;
            gm: components["schemas"]["GmDesk"] | null;
            /** Gm Persona */
            gm_persona: string | null;
            /** Has Pending Work */
            has_pending_work: boolean;
            /** Id */
            id: string;
            /** Images */
            images: {
                [key: string]: components["schemas"]["ImageView"];
            };
            /** Last Read Seq */
            last_read_seq: number;
            /** Last Seq */
            last_seq: number;
            me: components["schemas"]["SeatDetail"] | null;
            /** Module Id */
            module_id: string;
            /** Module Version Id */
            module_version_id: string;
            /** My Seat Id */
            my_seat_id: string | null;
            /**
             * Pace
             * @enum {string}
             */
            pace: "active" | "paused";
            pending_roll: components["schemas"]["PendingRoll"] | null;
            /** Pending Speakers */
            pending_speakers: string[];
            /** Rules Name */
            rules_name: string;
            /** Scene Image */
            scene_image?: string | null;
            /** Scene Place */
            scene_place: string | null;
            /** Scene Time */
            scene_time: string;
            /** Scene Title */
            scene_title: string;
            /** Seats */
            seats: components["schemas"]["SeatPublic"][];
            /**
             * Status
             * @enum {string}
             */
            status: "active" | "ended";
            /** Title */
            title: string;
            /** Unread Count */
            unread_count: number;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
            /** Working Phase */
            working_phase: ("preparing" | "thinking" | "narrating") | null;
            /** Working Seat Id */
            working_seat_id: string | null;
        };
        /** GameEvent */
        GameEvent: {
            /** Author Seat Id */
            author_seat_id?: string | null;
            /** Client Key */
            client_key?: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * @default {
             *       "mechanics": {},
             *       "voice": "",
             *       "shared": []
             *     }
             */
            detail: components["schemas"]["EventDetail"];
            /** Game Id */
            game_id: string;
            /** Id */
            id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "narration" | "speech" | "action" | "roll" | "state" | "scene" | "whisper" | "reveal" | "system" | "ooc" | "note" | "calculation";
            /** Seq */
            seq: number;
            /**
             * Text
             * @default
             */
            text: string;
            visibility: components["schemas"]["EventVisibility"];
        };
        /** GameIn */
        GameIn: {
            /**
             * Client Key
             * @description Idempotency key for game creation.
             */
            client_key?: string | null;
            /**
             * Gm Persona
             * @description How the GM speaks and runs the table; empty uses the default.
             * @default
             */
            gm_persona: string;
            /** Seats */
            seats?: components["schemas"]["SeatPlanIn"][];
            /**
             * Title
             * @default
             */
            title: string;
        };
        /** GamePage */
        GamePage: {
            /** Items */
            items: components["schemas"]["GameSummary"][];
            /** Next Cursor */
            next_cursor: string | null;
        };
        /**
         * GameRecap
         * @description Viewer-scoped full-history recap for a game.
         */
        GameRecap: {
            /**
             * Clues
             * @default []
             */
            clues: components["schemas"]["RecapClue"][];
            /** Crit Fail Count */
            crit_fail_count: number;
            /** Crit Success Count */
            crit_success_count: number;
            /** Duration Seconds */
            duration_seconds: number;
            /**
             * Ended At
             * Format: date-time
             */
            ended_at: string;
            /**
             * Last Lines
             * @default []
             */
            last_lines: components["schemas"]["RecapLine"][];
            /** Roll Count */
            roll_count: number;
            /** Scene Count */
            scene_count: number;
            /**
             * Started At
             * Format: date-time
             */
            started_at: string;
        };
        /** GameSummary */
        GameSummary: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Events */
            events: number;
            /**
             * Gm Kind
             * @enum {string}
             */
            gm_kind: "ai" | "human";
            /** Id */
            id: string;
            /** Module Id */
            module_id: string;
            /** Seats */
            seats: number;
            /**
             * Status
             * @enum {string}
             */
            status: "active" | "ended";
            /** Title */
            title: string;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
        };
        /** GcReport */
        GcReport: {
            /** Dry Run */
            dry_run: boolean;
            /** Freed Bytes */
            freed_bytes: number;
            /**
             * Orphan Refs
             * @default []
             */
            orphan_refs: string[];
            /** Orphans */
            orphans: number;
            /** Scanned */
            scanned: number;
        };
        /** GenerateIn */
        GenerateIn: {
            /** Entity Id */
            entity_id?: string | null;
            /**
             * Prompt
             * @default
             */
            prompt: string;
            /**
             * Search Query
             * @default
             */
            search_query: string;
            /**
             * Selected Text
             * @default
             */
            selected_text: string;
            /**
             * Web Search
             * @default false
             */
            web_search: boolean;
        };
        /**
         * GmDesk
         * @description The GM desk shared by human and AI controllers.
         */
        GmDesk: {
            /**
             * Director Brief
             * @default
             */
            director_brief: string;
            /**
             * Documents
             * @default []
             */
            documents: components["schemas"]["DocumentState"][];
            /** Game State */
            game_state: components["schemas"]["StateItem"][];
            /**
             * Notes
             * @default
             */
            notes: string;
            /** Seats */
            seats: components["schemas"]["SeatDetail"][];
            /** Threads */
            threads: components["schemas"]["WhisperThread"][];
        };
        /**
         * GmNotesIn
         * @description The GM's scratchpad.
         */
        GmNotesIn: {
            /** Notes */
            notes?: string | null;
        };
        /** GmPersonaIn */
        GmPersonaIn: {
            /**
             * Persona
             * @description How the GM speaks and runs the table; empty uses the default.
             */
            persona: string;
        };
        /** GmRollIn */
        GmRollIn: {
            /** Actor */
            actor: string;
            /**
             * Basis
             * @description How the formula and target were derived.
             * @default
             */
            basis: string;
            /** Client Key */
            client_key?: string | null;
            /**
             * Comparator
             * @default >=
             * @enum {string}
             */
            comparator: ">=" | "<=" | ">" | "<";
            /** Formula */
            formula: string;
            /**
             * Reason
             * @default
             */
            reason: string;
            /**
             * Secret
             * @default false
             */
            secret: boolean;
            /** Target */
            target?: number | null;
        };
        /**
         * HarnessSettings
         * @description Spill and compaction preferences for a role.
         */
        HarnessSettings: {
            /**
             * Compact
             * @description Compact the history in the background as it approaches the context window
             * @default true
             */
            compact: boolean;
            /**
             * Compact Keep Messages
             * @description Recent messages to preserve verbatim during summarization
             * @default 8
             */
            compact_keep_messages: number;
            /**
             * Compact Keep Tool Pairs
             * @description Recent tool calls to keep during compaction
             * @default 3
             */
            compact_keep_tool_pairs: number;
            /**
             * Compact Target Fraction
             * @description Fraction of the model context window that triggers compaction
             * @default 0.7
             */
            compact_target_fraction: number;
            /**
             * Compact Trigger Tokens
             * @description Absolute history size in tokens that also triggers compaction; the lower threshold wins
             */
            compact_trigger_tokens?: number | null;
            /**
             * Spill
             * @description Store long tool results and retain a preview for retrieval
             * @default true
             */
            spill: boolean;
            /**
             * Spill Over Chars
             * @description Maximum tool result length before storing it separately
             * @default 8000
             */
            spill_over_chars: number;
            /**
             * Spill Preview Chars
             * @description Length of a stored tool result preview
             * @default 1000
             */
            spill_preview_chars: number;
        };
        /**
         * HarnessSettingsIn
         * @description Partial update to harness options.
         */
        HarnessSettingsIn: {
            /** Compact */
            compact?: boolean | null;
            /** Compact Keep Messages */
            compact_keep_messages?: number | null;
            /** Compact Keep Tool Pairs */
            compact_keep_tool_pairs?: number | null;
            /** Compact Target Fraction */
            compact_target_fraction?: number | null;
            /**
             * Compact Trigger Tokens
             * @description Absolute trigger in tokens; send null to clear it
             */
            compact_trigger_tokens?: number | null;
            /** Spill */
            spill?: boolean | null;
            /** Spill Over Chars */
            spill_over_chars?: number | null;
            /** Spill Preview Chars */
            spill_preview_chars?: number | null;
        };
        /** HTTPValidationError */
        HTTPValidationError: {
            /** Detail */
            detail?: components["schemas"]["ValidationError"][];
        };
        /**
         * ImageView
         * @description An image as payloads carry it: the content digest, the original size and the face variant name.
         *
         *     Clients build every image address from these values, so payloads never contain a URL or a storage location.
         */
        ImageView: {
            /**
             * Face
             * @description Variant name of the face crop, such as face-384-122-768
             */
            face: string;
            /** Height */
            height: number;
            /**
             * Key
             * @description SHA-256 digest of the stored original
             */
            key: string;
            /** @description Automatic frame for use as a character portrait */
            portrait_frame?: components["schemas"]["StageFrame"] | null;
            /** @description Author's stage frame for any use of this asset */
            stage_frame?: components["schemas"]["StageFrame"] | null;
            /** Width */
            width: number;
        };
        /** InviteIn */
        InviteIn: {
            /** Expires In Days */
            expires_in_days?: number | null;
        };
        /**
         * InviteOut
         * @description New invitation and its one-time claim URL.
         */
        InviteOut: {
            /**
             * Expires At
             * Format: date-time
             */
            expires_at: string;
            /** Game Id */
            game_id: string;
            /** Id */
            id: string;
            /** Seat Id */
            seat_id: string;
            /** Url */
            url: string;
        };
        /**
         * InvitePreviewOut
         * @description Public, spoiler-free preview of an invitation.
         */
        InvitePreviewOut: {
            /**
             * Expires At
             * Format: date-time
             */
            expires_at: string;
            /** Game Title */
            game_title?: string | null;
            /** Hosting Mode */
            hosting_mode?: ("ai" | "human") | null;
            /** Module Title */
            module_title?: string | null;
            /** Seat Name */
            seat_name?: string | null;
            seat_portrait?: components["schemas"]["ImageView"] | null;
            /** Seat Summary */
            seat_summary?: string | null;
            /** Seated Count */
            seated_count?: number | null;
            /**
             * Status
             * @enum {string}
             */
            status: "valid" | "expired" | "claimed" | "seat_occupied";
        };
        /**
         * InviteStatusOut
         * @description Invitation status without the claim credential.
         */
        InviteStatusOut: {
            /** Claimed */
            claimed: boolean;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Expires At
             * Format: date-time
             */
            expires_at: string;
            /** Id */
            id: string;
            /** Seat Id */
            seat_id: string;
        };
        JsonValue: unknown;
        /** KnowledgePageOut */
        KnowledgePageOut: {
            /**
             * Source
             * @enum {string}
             */
            source: "world" | "self";
            /** Text */
            text: string;
            /** Title */
            title: string;
        };
        /** LibraryEntry */
        LibraryEntry: {
            /**
             * Aliases
             * @default []
             */
            aliases: string[];
            /** Doc Type */
            doc_type: string;
            /** Document Id */
            document_id: string;
            /** Name */
            name: string;
            /** Snapshot Id */
            snapshot_id: string;
            /**
             * World Name
             * @default
             */
            world_name: string;
        };
        /** LibraryOut */
        LibraryOut: {
            /** Active Game Count */
            active_game_count: number;
            current_game: components["schemas"]["GameSummary"] | null;
            games: components["schemas"]["GamePage"];
            /** Modules */
            modules: components["schemas"]["ModuleCardOut"][];
            /** Samples */
            samples: components["schemas"]["SampleOut"][];
        };
        /** LobbyOut */
        LobbyOut: {
            cover: components["schemas"]["ImageView"] | null;
            /** Description */
            description: string;
            /** Images */
            images: {
                [key: string]: components["schemas"]["ImageView"];
            };
            /** Seats */
            seats: components["schemas"]["LobbySeatOut"][];
            /** Seed */
            seed: string;
            /** Title */
            title: string;
            version: components["schemas"]["ModuleVersionOut"];
        };
        /** LobbySeatOut */
        LobbySeatOut: {
            /**
             * Aliases
             * @default []
             */
            aliases: string[];
            /** @description The character portrait, if it has one */
            avatar: components["schemas"]["ImageView"] | null;
            /** Entity Id */
            entity_id: string;
            /** Name */
            name: string;
            /**
             * Role
             * @enum {string}
             */
            role: "gm" | "player" | "npc";
            /** Summary */
            summary: string;
        };
        /** MarkdownFileIn */
        MarkdownFileIn: {
            /** Filename */
            filename: string;
            /** Text */
            text: string;
        };
        /** MarkdownImportCommitIn */
        MarkdownImportCommitIn: {
            /** Actions */
            actions?: {
                [key: string]: "create" | "replace" | "skip";
            };
            /** Files */
            files: components["schemas"]["MarkdownFileIn"][];
        };
        /** MarkdownImportIn */
        MarkdownImportIn: {
            /** Files */
            files: components["schemas"]["MarkdownFileIn"][];
        };
        /** MarkdownImportOut */
        MarkdownImportOut: {
            /** Created */
            created: string[];
            /** Replaced */
            replaced: string[];
            /** Skipped */
            skipped: string[];
        };
        /** MarkdownImportPreviewOut */
        MarkdownImportPreviewOut: {
            /** Entries */
            entries: components["schemas"]["EntryPlanOut"][];
        };
        /** MediaPatch */
        MediaPatch: {
            /** Caption */
            caption?: string | null;
            /** @description Face box in the pixels of the original; null restores the default box */
            focus?: components["schemas"]["FaceFocus"] | null;
            /** License Note */
            license_note?: string | null;
            /** Role */
            role?: string | null;
            /** @description Stage crop in original pixels; null restores automatic framing */
            stage_frame?: components["schemas"]["StageFrame"] | null;
            /** Tags */
            tags?: string[] | null;
            /** Title */
            title?: string | null;
        };
        /** MeOut */
        MeOut: {
            /** Game Id */
            game_id?: string | null;
            /** Is Guest */
            is_guest: boolean;
            principal: components["schemas"]["Principal"];
            /** Seat Id */
            seat_id?: string | null;
        };
        /** MessageResult */
        MessageResult: {
            message: components["schemas"]["AuthoringMessage"];
            proposal: components["schemas"]["Proposal"] | null;
            session: components["schemas"]["AuthoringSession"];
        };
        /** ModelCatalogOut */
        ModelCatalogOut: {
            /**
             * Fetched At
             * @description Time the catalog was fetched from models.dev
             */
            fetched_at: string | null;
            /**
             * Models
             * @description Number of text models in the catalog
             */
            models: number;
            /**
             * Origin
             * @description Catalog origin: bundled snapshot or locally refreshed cache
             * @enum {string}
             */
            origin: "snapshot" | "cache";
            /**
             * Url
             * @description Catalog source
             */
            url: string;
        };
        /**
         * ModelDefaults
         * @description Default and low-cost model selections.
         */
        ModelDefaults: {
            /**
             * Cheap
             * @description Model for classification and summarization
             * @default
             */
            cheap: string;
            /**
             * Default
             * @description Default model when a role has no override
             * @default
             */
            default: string;
        };
        /** ModelDefaultsOut */
        ModelDefaultsOut: {
            /** @description Saved default models (empty for automatic selection) */
            configured: components["schemas"]["ModelDefaults"];
            /** @description Effective models for each slot */
            effective: components["schemas"]["ModelDefaults"];
            /**
             * Forced
             * @description Forced model set by FIRESIDE_MODEL
             */
            forced?: string | null;
        };
        /** ModelIn */
        ModelIn: {
            /** Model Id */
            model_id: string | null;
        };
        /** Module */
        Module: {
            /** Cover Ref */
            cover_ref?: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Front Page Id */
            front_page_id: string;
            /** Id */
            id: string;
            /**
             * Revision
             * @default 1
             */
            revision: number;
            /**
             * Rules
             * @default
             */
            rules: string;
            /**
             * Seed
             * @default
             */
            seed: string;
            /** Source World Id */
            source_world_id?: string | null;
            /**
             * Sources
             * @default []
             */
            sources: components["schemas"]["WorldSource"][];
            /** Title */
            title: string;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
            /** World Id */
            world_id: string;
        };
        /**
         * ModuleBookOut
         * @description Module documents available to the GM.
         */
        ModuleBookOut: {
            /** Core Markdown */
            core_markdown: string;
            /** Entries */
            entries: components["schemas"]["BookEntryOut"][];
            /** File Tree */
            file_tree: components["schemas"]["TreeNode"][];
            /** Has Rule Snapshot */
            has_rule_snapshot: boolean;
            /** Images */
            images?: {
                [key: string]: components["schemas"]["ImageView"];
            };
            /** Seed */
            seed: string;
            /** Title */
            title: string;
            /** World Sources */
            world_sources: components["schemas"]["WorldSource"][];
        };
        /** ModuleCardOut */
        ModuleCardOut: {
            /** @description The module cover image, if configured */
            cover: components["schemas"]["ImageView"] | null;
            /** Id */
            id: string;
            latest_version: components["schemas"]["ModuleVersionOut"] | null;
            /** Missing */
            missing: string[];
            /** Seed */
            seed: string;
            /** Title */
            title: string;
        };
        /** ModuleFrontPageOut */
        ModuleFrontPageOut: {
            cover: components["schemas"]["ImageView"] | null;
            /** Description */
            description: string;
            /** Images */
            images: {
                [key: string]: components["schemas"]["ImageView"];
            };
            /** Seed */
            seed: string;
            /** Title */
            title: string;
        };
        /** ModuleIn */
        ModuleIn: {
            /**
             * Cover Ref
             * @description Optional cover image media asset ID
             */
            cover_ref?: string | null;
            /**
             * Library World Ids
             * @default []
             */
            library_world_ids: string[];
            /**
             * Rules
             * @description Optional rule system identifier
             */
            rules?: string | null;
            /**
             * Seed
             * @default
             */
            seed: string;
            /** Source World Id */
            source_world_id?: string | null;
            /** Title */
            title: string;
        };
        /**
         * ModuleListItem
         * @description A module with the count of seated characters its list card shows.
         */
        ModuleListItem: {
            /** Cover Ref */
            cover_ref?: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Front Page Id */
            front_page_id: string;
            /** Id */
            id: string;
            /**
             * Revision
             * @default 1
             */
            revision: number;
            /**
             * Rules
             * @default
             */
            rules: string;
            /** Seated */
            seated: number;
            /**
             * Seed
             * @default
             */
            seed: string;
            /** Source World Id */
            source_world_id?: string | null;
            /**
             * Sources
             * @default []
             */
            sources: components["schemas"]["WorldSource"][];
            /** Title */
            title: string;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
            /** World Id */
            world_id: string;
        };
        /** ModulePatch */
        ModulePatch: {
            /**
             * Clear Cover
             * @default false
             */
            clear_cover: boolean;
            /**
             * Cover Ref
             * @description Cover image media asset ID; null clears the cover when provided
             */
            cover_ref?: string | null;
            /** Expected Revision */
            expected_revision: number;
            /** File Tree */
            file_tree?: components["schemas"]["TreeNode"][] | null;
            /** Library World Ids */
            library_world_ids?: string[] | null;
            /**
             * Rules
             * @description Rule system identifier; an empty value removes the binding
             */
            rules?: string | null;
            /** Seed */
            seed?: string | null;
            /** Title */
            title?: string | null;
        };
        /**
         * ModuleVersionOut
         * @description A saved module revision.
         */
        ModuleVersionOut: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Fingerprint */
            fingerprint: string;
            /** Id */
            id: string;
            /** Label */
            label: string;
            /** Module Id */
            module_id: string;
            /** Number */
            number: number;
        };
        /** ModuleWorkspaceOut */
        ModuleWorkspaceOut: {
            /** @description The module cover image, if configured */
            cover: components["schemas"]["ImageView"] | null;
            latest_version: components["schemas"]["ModuleVersionOut"] | null;
            /** Missing */
            missing: string[];
            module: components["schemas"]["Module"];
            rule_schema: components["schemas"]["RuleDocumentSchema"];
            world: components["schemas"]["World"];
        };
        /** NarrationIn */
        NarrationIn: {
            /** Client Key */
            client_key?: string | null;
            /** Doc */
            doc?: string | null;
            /** Image */
            image?: string | null;
            /** Source Snapshot Id */
            source_snapshot_id?: string | null;
            /**
             * Text
             * @default
             */
            text: string;
        };
        /** NotebookIn */
        NotebookIn: {
            /** Markdown */
            markdown: string;
        };
        /**
         * NpcLineIn
         * @description Speech and action for an unseated character.
         */
        NpcLineIn: {
            /**
             * Action
             * @default
             */
            action: string;
            /** Client Key */
            client_key?: string | null;
            /** Name */
            name: string;
            /**
             * Speech
             * @default
             */
            speech: string;
        };
        /** OccupantIn */
        OccupantIn: {
            /**
             * Occupant
             * @enum {string}
             */
            occupant: "ai" | "me" | "open";
        };
        /** Operation */
        Operation: {
            /**
             * Action
             * @enum {string}
             */
            action: "create_entity" | "update_entity" | "update_world" | "update_module" | "replace_tree";
            /** Aliases */
            aliases?: string[] | null;
            /** Attributes */
            attributes?: {
                [key: string]: components["schemas"]["JsonValue"];
            } | null;
            before?: components["schemas"]["BeforeState"] | null;
            /** Body Markdown */
            body_markdown?: string | null;
            conflict?: components["schemas"]["OperationConflict"] | null;
            /** Description */
            description?: string | null;
            /** Doc Type */
            doc_type?: string | null;
            /** Entity Id */
            entity_id?: string | null;
            /** File Tree */
            file_tree?: components["schemas"]["TreeNode"][] | null;
            /** Merge Status */
            merge_status?: ("clean" | "needs_review") | null;
            /** Name */
            name?: string | null;
            /** Summary */
            summary?: string | null;
        };
        /**
         * OperationConflict
         * @description Three-way conflict details attached when an operation needs author review before applying.
         */
        OperationConflict: {
            base?: components["schemas"]["BeforeState"] | null;
            /**
             * Conflicting Fields
             * @default []
             */
            conflicting_fields: string[];
            /** Current Fingerprint */
            current_fingerprint?: string | null;
            /**
             * Detail
             * @default
             */
            detail: string;
            ours?: components["schemas"]["BeforeState"] | null;
            /** Reason */
            reason: string;
            theirs?: components["schemas"]["BeforeState"] | null;
        };
        /**
         * OperationResolution
         * @description Per-operation author decision supplied when retrying apply after conflict review.
         */
        OperationResolution: {
            /** Aliases */
            aliases?: string[] | null;
            /** Attributes */
            attributes?: {
                [key: string]: components["schemas"]["JsonValue"];
            } | null;
            /** Body Markdown */
            body_markdown?: string | null;
            /**
             * Choice
             * @enum {string}
             */
            choice: "use_proposal" | "keep_current" | "manual";
            /** Description */
            description?: string | null;
            /** Doc Type */
            doc_type?: string | null;
            /** Expected Fingerprint */
            expected_fingerprint?: string | null;
            /** File Tree */
            file_tree?: components["schemas"]["TreeNode"][] | null;
            /** Name */
            name?: string | null;
            /** Operation Index */
            operation_index: number;
            /** Summary */
            summary?: string | null;
        };
        /** Origin */
        Origin: {
            /**
             * Kind
             * @default blank
             * @enum {string}
             */
            kind: "blank" | "sample" | "imported" | "forked";
            /** Source Ref */
            source_ref?: string | null;
        };
        /** PaceIn */
        PaceIn: {
            /**
             * Pace
             * @enum {string}
             */
            pace: "active" | "paused";
        };
        /**
         * PendingRoll
         * @description The roll at the head of the floor queue, as the table shows it to the roller and the GM.
         */
        PendingRoll: {
            /**
             * Basis
             * @default
             */
            basis: string;
            /**
             * Comparator
             * @default >=
             * @enum {string}
             */
            comparator: ">=" | "<=" | ">" | "<";
            /** Formula */
            formula: string;
            /**
             * Reason
             * @default
             */
            reason: string;
            /** Seat Id */
            seat_id: string;
            /** Target */
            target?: number | null;
        };
        /** PolicyOut */
        PolicyOut: {
            /** Max Upload Mb */
            max_upload_mb: number;
            /** Test Model */
            test_model: boolean;
        };
        /** PostIn */
        PostIn: {
            /**
             * Action
             * @default
             */
            action: string;
            /** Client Key */
            client_key?: string | null;
            /**
             * Kind
             * @default story
             * @enum {string}
             */
            kind: "story" | "ooc";
            /**
             * Speech
             * @default
             */
            speech: string;
        };
        /**
         * PreferencesConfig
         * @description Default display, language and currency preferences.
         */
        PreferencesConfig: {
            /** Avatar Ref */
            avatar_ref?: string | null;
            /**
             * Currency
             * @default CNY
             * @enum {string}
             */
            currency: "CNY" | "USD";
            /**
             * Display Name
             * @default
             */
            display_name: string;
            /**
             * Fx Rate
             * @default 7.2
             */
            fx_rate: number;
            /**
             * Language
             * @default zh-CN
             */
            language: string;
            /**
             * Theme
             * @default system
             */
            theme: string;
        };
        /** Principal */
        Principal: {
            /** Avatar Ref */
            avatar_ref?: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Display Name
             * @default
             */
            display_name: string;
            /** Id */
            id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "owner" | "guest";
        };
        /** PropertySchema */
        PropertySchema: {
            /**
             * Aliases
             * @default []
             */
            aliases: string[];
            /**
             * Default
             * @default
             */
            default: string;
            /**
             * Group
             * @default
             */
            group: string;
            /**
             * Hint
             * @default
             */
            hint: string;
            /** Key */
            key: string;
            /**
             * Kind
             * @default text
             * @enum {string}
             */
            kind: "text" | "number" | "boolean" | "select" | "list" | "object";
            /**
             * Options
             * @default []
             */
            options: string[];
        };
        /** Proposal */
        Proposal: {
            /**
             * Applied Operation Indexes
             * @default []
             */
            applied_operation_indexes: number[];
            /** Base Revision */
            base_revision: string;
            /** Citations */
            citations: components["schemas"]["Citation"][];
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Id */
            id: string;
            /** Module Id */
            module_id?: string | null;
            /** Operations */
            operations: components["schemas"]["Operation"][];
            /** Resolved At */
            resolved_at?: string | null;
            /**
             * Result Ids
             * @default []
             */
            result_ids: string[];
            /**
             * Revision
             * @default 0
             */
            revision: number;
            /** Session Id */
            session_id: string | null;
            /**
             * Status
             * @enum {string}
             */
            status: "pending" | "applied" | "rejected";
            /** Summary */
            summary: string;
            target?: components["schemas"]["AuthoringTarget"] | null;
            /** World Id */
            world_id: string;
        };
        /** ProposalPatch */
        ProposalPatch: {
            /** Expected Revision */
            expected_revision: number;
            /** Operations */
            operations: components["schemas"]["Operation"][];
        };
        /** ProviderIn */
        ProviderIn: {
            /** Api Key */
            api_key?: string | null;
            /** Base Url */
            base_url?: string | null;
            /**
             * Clear Key
             * @default false
             */
            clear_key: boolean;
            /** Name */
            name: string;
        };
        /** ProvidersIn */
        ProvidersIn: {
            /** Providers */
            providers: components["schemas"]["ProviderIn"][];
        };
        /** ReadingCursorIn */
        ReadingCursorIn: {
            /** Last Read Seq */
            last_read_seq: number;
        };
        /** ReadingProgress */
        ReadingProgress: {
            /** Last Read Seq */
            last_read_seq: number;
            /** Unread Count */
            unread_count: number;
        };
        /**
         * RealtimeAccepted
         * @description The server accepted an asynchronous request.
         */
        RealtimeAccepted: {
            reply: components["schemas"]["ReplyState"];
            /** Reply Id */
            reply_id: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "accepted";
        };
        /**
         * RealtimeAuth
         * @description Authenticate a newly opened connection.
         */
        RealtimeAuth: {
            /**
             * Token
             * @default null
             */
            token: string | null;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "auth";
        };
        /** RealtimeAuthoringCancel */
        RealtimeAuthoringCancel: {
            /** Reply Id */
            reply_id: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "authoring.cancel";
        };
        /**
         * RealtimeAuthoringSend
         * @description Request an idempotent authoring reply that continues across reconnects.
         */
        RealtimeAuthoringSend: {
            message: components["schemas"]["AuthoringMessageIn"];
            /** Reply Id */
            reply_id: string;
            /** Session Id */
            session_id: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "authoring.send";
        };
        /** RealtimeClientMessage */
        RealtimeClientMessage: components["schemas"]["RealtimeAuth"] | components["schemas"]["RealtimeSubscribe"] | components["schemas"]["RealtimeUnsubscribe"] | components["schemas"]["RealtimeAuthoringSend"] | components["schemas"]["RealtimeAuthoringCancel"] | components["schemas"]["RealtimeDocSubscribe"] | components["schemas"]["RealtimeDocUpdate"];
        /**
         * RealtimeDocAck
         * @description Every `doc.update` up to `seq` is stored durably; `version` is the stored version it reached, base64.
         */
        RealtimeDocAck: {
            /** Seq */
            seq: number;
            /** Sub */
            sub: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "doc.ack";
            /** Version */
            version: string;
        };
        /**
         * RealtimeDocChange
         * @description Operations another editor or a server-side write added to the document, base64.
         */
        RealtimeDocChange: {
            /** Sub */
            sub: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "doc.change";
            /** Update */
            update: string;
        };
        /**
         * RealtimeDocReset
         * @description The stored body was replaced (a module rewrite restored to its original): discard local state and subscribe
         *     again without a version.
         */
        RealtimeDocReset: {
            /** Sub */
            sub: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "doc.reset";
        };
        /**
         * RealtimeDocSubscribe
         * @description Join a document's collaboration room.
         *
         *     `version` is the client's encoded Loro version vector, base64; the server answers with `doc.sync` carrying what
         *     the client lacks. Without a version the client receives a full snapshot. The client then sends, as `doc.update`,
         *     whatever it has beyond the stored version that `doc.sync` reports.
         */
        RealtimeDocSubscribe: {
            /** Entity Id */
            entity_id: string;
            /** Sub */
            sub: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "doc.subscribe";
            /**
             * Version
             * @default null
             */
            version: string | null;
        };
        /**
         * RealtimeDocSync
         * @description The answer to `doc.subscribe`: the operations the client lacks and the version the server has stored durably,
         *     both base64.
         */
        RealtimeDocSync: {
            /** Sub */
            sub: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "doc.sync";
            /** Update */
            update: string;
            /** Version */
            version: string;
        };
        /**
         * RealtimeDocUpdate
         * @description A Loro update the client made, base64. `seq` increases per subscription and is echoed by `doc.ack`.
         */
        RealtimeDocUpdate: {
            /** Seq */
            seq: number;
            /** Sub */
            sub: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "doc.update";
            /** Update */
            update: string;
        };
        /**
         * RealtimeError
         * @description A protocol or application error.
         *
         *     For document subscriptions `fatal` says whether retrying can succeed: a fatal error ends the subscription and the
         *     client stops retrying; otherwise the client subscribes again with its version. `seq` names the `doc.update` that
         *     failed.
         */
        RealtimeError: {
            code: components["schemas"]["ErrorCode"];
            /** Detail */
            detail: string;
            /**
             * Fatal
             * @default null
             */
            fatal: boolean | null;
            /**
             * Reply Id
             * @default null
             */
            reply_id: string | null;
            /**
             * Seq
             * @default null
             */
            seq: number | null;
            /**
             * Sub
             * @default null
             */
            sub: string | null;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "error";
        };
        /**
         * RealtimeEvent
         * @description An authorized data frame for a subscription.
         */
        RealtimeEvent: {
            /** Data */
            data: {
                [key: string]: unknown;
            };
            /** Event */
            event: string;
            /**
             * Id
             * @default null
             */
            id: string | null;
            /** Sub */
            sub: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "event";
        };
        /** RealtimeHeartbeat */
        RealtimeHeartbeat: {
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "heartbeat";
        };
        /**
         * RealtimeReady
         * @description The connection is authenticated.
         */
        RealtimeReady: {
            /** Boot Id */
            boot_id: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "ready";
        };
        /**
         * RealtimeResync
         * @description The cursor expired and a new snapshot is required.
         */
        RealtimeResync: {
            /**
             * Reason
             * @enum {string}
             */
            reason: "evicted" | "restarted";
            /** Sub */
            sub: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "resync";
        };
        /** RealtimeServerMessage */
        RealtimeServerMessage: components["schemas"]["RealtimeReady"] | components["schemas"]["RealtimeSubscribed"] | components["schemas"]["RealtimeEvent"] | components["schemas"]["RealtimeResync"] | components["schemas"]["RealtimeAccepted"] | components["schemas"]["RealtimeDocSync"] | components["schemas"]["RealtimeDocChange"] | components["schemas"]["RealtimeDocAck"] | components["schemas"]["RealtimeDocReset"] | components["schemas"]["RealtimeError"] | components["schemas"]["RealtimeHeartbeat"];
        /**
         * RealtimeSubscribe
         * @description Subscribe to a topic and optionally resume from a cursor.
         */
        RealtimeSubscribe: {
            /**
             * Cursor
             * @default null
             */
            cursor: string | null;
            /** Sub */
            sub: string;
            topic: components["schemas"]["RealtimeTopic"];
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "subscribe";
        };
        /** RealtimeSubscribed */
        RealtimeSubscribed: {
            /** Sub */
            sub: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "subscribed";
        };
        /** RealtimeTopic */
        RealtimeTopic: {
            /** Id */
            id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "game" | "world" | "authoring";
        };
        /** RealtimeUnsubscribe */
        RealtimeUnsubscribe: {
            /** Sub */
            sub: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "unsubscribe";
        };
        /**
         * RecapClue
         * @description A revealed clue deduplicated across visible reveal events.
         */
        RecapClue: {
            /** Key */
            key: string;
            /** Text */
            text: string;
            /** Title */
            title: string;
        };
        /**
         * RecapLine
         * @description A character's final visible spoken or action line.
         */
        RecapLine: {
            /** Key */
            key: string;
            /** Seat Id */
            seat_id?: string | null;
            /** Speaker */
            speaker: string;
            /** Text */
            text: string;
        };
        /** ReferenceIn */
        ReferenceIn: {
            /** Document Id */
            document_id: string;
            /**
             * Name
             * @default
             */
            name: string;
            /** Snapshot Id */
            snapshot_id: string;
        };
        /**
         * References
         * @description All persistent uses of a media asset.
         */
        References: {
            /**
             * Entity Avatar Ids
             * @default []
             */
            entity_avatar_ids: string[];
            /**
             * Entity Body Ids
             * @default []
             */
            entity_body_ids: string[];
            /**
             * Entity Meta Ids
             * @default []
             */
            entity_meta_ids: string[];
            /**
             * Module Cover Ids
             * @default []
             */
            module_cover_ids: string[];
            /**
             * Module Version Ids
             * @default []
             */
            module_version_ids: string[];
            /**
             * Principal Ids
             * @default []
             */
            principal_ids: string[];
            /**
             * Rule Snapshot Ids
             * @default []
             */
            rule_snapshot_ids: string[];
            /**
             * World Snapshot Ids
             * @default []
             */
            world_snapshot_ids: string[];
        };
        /** ReplyError */
        ReplyError: {
            code: components["schemas"]["ErrorCode"];
            /** Detail */
            detail: string;
        };
        /**
         * ReplyState
         * @description Snapshot of a reply in progress or its terminal outcome.
         */
        ReplyState: {
            /**
             * Answer
             * @description Accumulated reply text
             * @default
             */
            answer: string;
            /**
             * Content
             * @description User message saved with a successful reply
             */
            content: string;
            /** Ended At */
            ended_at?: string | null;
            error?: components["schemas"]["ReplyError"] | null;
            /** Reply Id */
            reply_id: string;
            /** @description Completed conversation turn */
            result?: components["schemas"]["MessageResult"] | null;
            /**
             * Started At
             * Format: date-time
             */
            started_at: string;
            /**
             * Status
             * @enum {string}
             */
            status: "running" | "succeeded" | "failed" | "cancelled";
            /** Status Args */
            status_args?: {
                [key: string]: string;
            } | null;
            /** Status Code */
            status_code?: string | null;
            /**
             * Status Message
             * @default
             */
            status_message: string;
        };
        /**
         * RevealIn
         * @description A clue: public to the scene without seats, otherwise private to exactly those seats.
         */
        RevealIn: {
            /** Client Key */
            client_key?: string | null;
            /** Doc */
            doc?: string | null;
            /** Image */
            image?: string | null;
            /**
             * Seats
             * @description Recipients; empty shows the scene.
             */
            seats?: string[];
            /** Source Snapshot Id */
            source_snapshot_id?: string | null;
            /**
             * Text
             * @default
             */
            text: string;
            /**
             * Title
             * @default
             */
            title: string;
        };
        /** RollIn */
        RollIn: {
            /** Client Key */
            client_key?: string | null;
            /** Seat Id */
            seat_id?: string | null;
        };
        /** RollOutcome */
        RollOutcome: {
            /**
             * Actor
             * @default
             */
            actor: string;
            /**
             * Basis
             * @default
             */
            basis: string;
            /**
             * Comparator
             * @default >=
             * @enum {string}
             */
            comparator: ">=" | "<=" | ">" | "<";
            /**
             * Dice
             * @default []
             */
            dice: number[];
            /** Formula */
            formula: string;
            /**
             * Reason
             * @default
             */
            reason: string;
            /**
             * Secret
             * @default false
             */
            secret: boolean;
            /** Success */
            success?: boolean | null;
            /** Target */
            target?: number | null;
            /** Value */
            value: number;
        };
        /** RollRequestIn */
        RollRequestIn: {
            /**
             * Basis
             * @description How the formula and target were derived.
             * @default
             */
            basis: string;
            /** Client Key */
            client_key?: string | null;
            /**
             * Comparator
             * @default >=
             * @enum {string}
             */
            comparator: ">=" | "<=" | ">" | "<";
            /** Formula */
            formula: string;
            /** Reason */
            reason: string;
            /** Seat Id */
            seat_id: string;
            /** Target */
            target?: number | null;
        };
        /** Rule */
        Rule: {
            /** Active Snapshot Id */
            active_snapshot_id?: string | null;
            /** Doc Types */
            doc_types: components["schemas"]["DocumentTypeSchema"][];
            /** System */
            system: string;
            /** Title */
            title: string;
            /** World Id */
            world_id: string;
        };
        /** RuleAiTestIn */
        RuleAiTestIn: {
            /** Entity Id */
            entity_id: string;
            /** Prompt */
            prompt: string;
        };
        /** RuleAiTestOut */
        RuleAiTestOut: {
            /** Calculations */
            calculations: components["schemas"]["RuleCalcOut"][];
            /** Reply */
            reply: string;
        };
        /** RuleCalcIn */
        RuleCalcIn: {
            /** Code */
            code: string;
            /** Entity Id */
            entity_id: string;
            /**
             * Reason
             * @default
             */
            reason: string;
        };
        /** RuleCalcOut */
        RuleCalcOut: {
            /** Code */
            code: string;
            /** Error */
            error: string;
            /** Reason */
            reason: string;
            result: components["schemas"]["JsonValue"];
            /** Summary */
            summary: string;
        };
        /** RuleDocumentSchema */
        RuleDocumentSchema: {
            /** Doc Types */
            doc_types: components["schemas"]["DocumentTypeSchema"][];
            /** System */
            system: string;
            /** Title */
            title: string;
        };
        /** RuleSaveIn */
        RuleSaveIn: {
            /**
             * Doc Types
             * @default []
             */
            doc_types: components["schemas"]["DocumentTypeSchema"][];
            /** Title */
            title: string;
        };
        /** RuleTextOut */
        RuleTextOut: {
            /** Images */
            images?: {
                [key: string]: components["schemas"]["ImageView"];
            };
            /** Text */
            text: string;
        };
        /** SampleOut */
        SampleOut: {
            /** @description The bundled sample cover image, if configured */
            cover: components["schemas"]["ImageView"] | null;
            /** Description */
            description: string;
            /** License Note */
            license_note: string;
            /** Module Id */
            module_id: string | null;
            /** Module Version Id */
            module_version_id: string | null;
            /** Name */
            name: string;
            /** Title */
            title: string;
        };
        /** SceneIn */
        SceneIn: {
            /**
             * Add Members
             * @description Seats entering the scene.
             */
            add_members?: string[];
            /** Client Key */
            client_key?: string | null;
            /** Image */
            image?: string | null;
            /**
             * Members
             * @description Every character seat on scene after the change.
             */
            members?: string[] | null;
            /** Place */
            place?: string | null;
            /**
             * Remove Members
             * @description Seats leaving the scene.
             */
            remove_members?: string[];
            /** Source Snapshot Id */
            source_snapshot_id?: string | null;
            /** Time */
            time?: string | null;
            /** Title */
            title?: string | null;
        };
        /**
         * SearchCapabilities
         * @description Search provider availability and display metadata.
         */
        SearchCapabilities: {
            /** Available */
            available: boolean;
            /** Label */
            label: string;
            /** Provider */
            provider: string;
            /** Reason */
            reason?: string | null;
        };
        /**
         * SeatDetail
         * @description Character details available to the controller and GM.
         */
        SeatDetail: {
            /** Body Markdown */
            body_markdown: string;
            /** Entity Id */
            entity_id: string | null;
            /** Images */
            images?: {
                [key: string]: components["schemas"]["ImageView"];
            };
            /** Name */
            name: string;
            /** Note */
            note: string;
            /**
             * Role
             * @enum {string}
             */
            role: "gm" | "player" | "npc";
            /** Seat Id */
            seat_id: string;
            /** State */
            state: components["schemas"]["StateItem"][];
            /** Summary */
            summary: string;
        };
        /**
         * SeatPlanIn
         * @description Set the controller and optional model for a seat.
         */
        SeatPlanIn: {
            /** Entity Id */
            entity_id?: string | null;
            /** Model Id */
            model_id?: string | null;
            /**
             * Occupant
             * @default ai
             * @enum {string}
             */
            occupant: "ai" | "me" | "open";
            /** Role */
            role?: ("gm" | "player" | "npc") | null;
        };
        /**
         * SeatPublic
         * @description Identity and controller of a visible seat.
         */
        SeatPublic: {
            /** Entity Id */
            entity_id: string | null;
            /** Id */
            id: string;
            /** Model Id */
            model_id: string | null;
            /** Name */
            name: string;
            /**
             * Occupant Kind
             * @enum {string}
             */
            occupant_kind: "ai" | "human";
            /** Occupant Name */
            occupant_name: string;
            /** On Scene */
            on_scene: boolean;
            /**
             * Role
             * @enum {string}
             */
            role: "gm" | "player" | "npc";
            /** Waiting For Player */
            waiting_for_player: boolean;
        };
        /**
         * SessionDetailView
         * @description An authoring session with messages and proposed changes.
         */
        SessionDetailView: {
            latest_reply?: components["schemas"]["ReplyState"] | null;
            /** Messages */
            messages: components["schemas"]["AuthoringMessage"][];
            /** Proposals */
            proposals: components["schemas"]["Proposal"][];
            session: components["schemas"]["AuthoringSession"];
        };
        /** SessionIn */
        SessionIn: {
            /**
             * Title
             * @default
             */
            title: string;
        };
        /**
         * SourceDocumentOut
         * @description A pinned world document returned to an authorized reader with its scoped body images.
         */
        SourceDocumentOut: {
            /**
             * Aliases
             * @default []
             */
            aliases: string[];
            /** Attributes */
            attributes?: {
                [key: string]: components["schemas"]["JsonValue"];
            };
            /** Avatar Ref */
            avatar_ref?: string | null;
            /**
             * Body Markdown
             * @default
             */
            body_markdown: string;
            /** Container Id */
            container_id: string;
            /**
             * Doc Type
             * @default text
             */
            doc_type: string;
            /** Id */
            id: string;
            /** Images */
            images?: {
                [key: string]: components["schemas"]["ImageView"];
            };
            meta?: components["schemas"]["CharacterMeta"] | null;
            /** Name */
            name: string;
            source?: components["schemas"]["DocumentSource"] | null;
            /**
             * Summary
             * @default
             */
            summary: string;
        };
        /**
         * StageFrame
         * @description A rectangular stage composition in pixels of the stored original.
         */
        StageFrame: {
            /** Height */
            height: number;
            /** Width */
            width: number;
            /** X */
            x: number;
            /** Y */
            y: number;
        };
        /** StateChange */
        StateChange: {
            /**
             * Doc Key
             * @default
             */
            doc_key: string;
            /**
             * Doc Name
             * @default
             */
            doc_name: string;
            /** Key */
            key: string;
            previous?: components["schemas"]["JsonValue"];
            /** Seat Id */
            seat_id?: string | null;
            /**
             * Seat Name
             * @default
             */
            seat_name: string;
            value: components["schemas"]["JsonValue"];
        };
        /**
         * StateIn
         * @description A runtime value: a document attribute when `doc` or `seat_id` names one, otherwise shared state.
         *
         *     A null value clears the runtime override and restores the frozen attribute.
         */
        StateIn: {
            /**
             * Doc
             * @description Document path, name or ID.
             */
            doc?: string | null;
            /** Key */
            key: string;
            /**
             * Seat Id
             * @description Shorthand for the seat's character document.
             */
            seat_id?: string | null;
            value: components["schemas"]["JsonValue"];
        };
        /**
         * StateItem
         * @description A runtime attribute value: shared game state when `doc_key` is empty, otherwise a document attribute.
         */
        StateItem: {
            /**
             * Doc Key
             * @default
             */
            doc_key: string;
            /** Game Id */
            game_id: string;
            /** Key */
            key: string;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
            value: components["schemas"]["JsonValue"];
        };
        /** ToolCallDto */
        ToolCallDto: {
            /** Args */
            args?: {
                [key: string]: unknown;
            };
            /** Error */
            error?: string | null;
            /**
             * Ms
             * @default 0
             */
            ms: number;
            /** Name */
            name: string;
            /**
             * Result Preview
             * @default
             */
            result_preview: string;
        };
        /** TreeNode */
        TreeNode: {
            /** Id */
            id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "folder" | "file";
            /**
             * Name
             * @default
             */
            name: string;
            /** Parent Id */
            parent_id?: string | null;
        };
        /** ValidationError */
        ValidationError: {
            /** Context */
            ctx?: Record<string, unknown>;
            /** Input */
            input?: unknown;
            /** Location */
            loc: (string | number)[];
            /** Message */
            msg: string;
            /** Error Type */
            type: string;
        };
        /** VersionIn */
        VersionIn: {
            /**
             * Label
             * @default
             */
            label: string;
        };
        /** WhisperIn */
        WhisperIn: {
            /** Client Key */
            client_key?: string | null;
            /** Seat Id */
            seat_id?: string | null;
            /** Text */
            text: string;
        };
        /** WhisperThread */
        WhisperThread: {
            /** Awaiting Gm */
            awaiting_gm: boolean;
            /** Messages */
            messages: components["schemas"]["GameEvent"][];
            /** Seat Id */
            seat_id: string;
        };
        /** World */
        World: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Description
             * @default
             */
            description: string;
            /**
             * File Tree
             * @default []
             */
            file_tree: components["schemas"]["TreeNode"][];
            /** Id */
            id: string;
            /**
             * Kind
             * @default world
             * @enum {string}
             */
            kind: "world" | "module" | "rule";
            /** License Note */
            license_note?: string | null;
            /** Name */
            name: string;
            origin?: components["schemas"]["Origin"];
            /**
             * Rules
             * @default
             */
            rules: string;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
        };
        /** WorldDetail */
        WorldDetail: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Description
             * @default
             */
            description: string;
            /**
             * File Tree
             * @default []
             */
            file_tree: components["schemas"]["TreeNode"][];
            /** Id */
            id: string;
            /**
             * Kind
             * @default world
             * @enum {string}
             */
            kind: "world" | "module" | "rule";
            /** License Note */
            license_note?: string | null;
            /** Name */
            name: string;
            origin?: components["schemas"]["Origin"];
            /**
             * Rules
             * @default
             */
            rules: string;
            stats: components["schemas"]["WorldStats"];
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
        };
        /** WorldIn */
        WorldIn: {
            /**
             * Description
             * @default
             */
            description: string;
            /** Name */
            name: string;
            /**
             * Rules
             * @default
             */
            rules: string;
        };
        /** WorldPatch */
        WorldPatch: {
            /** Description */
            description?: string | null;
            /** File Tree */
            file_tree?: components["schemas"]["TreeNode"][] | null;
            /** License Note */
            license_note?: string | null;
            /** Name */
            name?: string | null;
            /** Rules */
            rules?: string | null;
        };
        /** WorldSource */
        WorldSource: {
            /** Name */
            name: string;
            /** Snapshot Id */
            snapshot_id: string;
            /** World Id */
            world_id: string;
        };
        /** WorldStats */
        WorldStats: {
            /**
             * Characters
             * @default 0
             */
            characters: number;
            /**
             * Entities
             * @default 0
             */
            entities: number;
        };
        /** WorldWorkspaceOut */
        WorldWorkspaceOut: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Description
             * @default
             */
            description: string;
            /**
             * File Tree
             * @default []
             */
            file_tree: components["schemas"]["TreeNode"][];
            /** Id */
            id: string;
            /**
             * Kind
             * @default world
             * @enum {string}
             */
            kind: "world" | "module" | "rule";
            /** License Note */
            license_note?: string | null;
            /** Name */
            name: string;
            origin?: components["schemas"]["Origin"];
            rule_schema: components["schemas"]["RuleDocumentSchema"];
            /**
             * Rules
             * @default
             */
            rules: string;
            stats: components["schemas"]["WorldStats"];
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    agent_loops_list: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AgentLoopDto"][];
                };
            };
        };
    };
    agent_templates_list: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AgentTemplateDto"][];
                };
            };
        };
    };
    agent_templates_update: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                role: "gm" | "player" | "npc" | "authoring_assistant";
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AgentTemplateIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AgentTemplateDto"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    agent_templates_reset: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                role: "gm" | "player" | "npc" | "authoring_assistant";
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AgentTemplateDto"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    agents_trace: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                trace_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AgentTraceDto"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    authoring_capabilities: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Capabilities"];
                };
            };
        };
    };
    authoring_proposals_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                proposal_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Proposal"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    authoring_proposals_update: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                proposal_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ProposalPatch"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Proposal"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    authoring_proposals_apply: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                proposal_id: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["ApplyIn"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Proposal"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    authoring_proposals_reject: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                proposal_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Proposal"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    authoring_sessions_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                session_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SessionDetailView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    authoring_messages_create: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                session_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AuthoringMessageIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MessageResult"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    health_doctor: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
        };
    };
    entities_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                entity_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EntityOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    entities_delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                entity_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    entities_update: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                entity_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["EntityPatch"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EntityOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_list: {
        parameters: {
            query?: {
                cursor?: string | null;
                exclude_game_id?: string | null;
                limit?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GamePage"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    agents_traces: {
        parameters: {
            query?: {
                limit?: number;
                seat_id?: string | null;
            };
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AgentTraceSummaryDto"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_book: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModuleBookOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_calculate: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CalculateIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_call: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CallIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_continue: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_request_director: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DirectorRequestIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_end: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_events: {
        parameters: {
            query?: {
                after_seq?: number;
                before_seq?: number | null;
                channel?: "story" | "private" | "ooc";
                limit?: number;
            };
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EventPage"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_gm_notes: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["GmNotesIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_gm_persona: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["GmPersonaIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_gm_roll: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["GmRollIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameEvent"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    access_invites: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["InviteStatusOut"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_narrate: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["NarrationIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_npc_line: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["NpcLineIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_pace: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PaceIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_pass: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PostIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_reading_cursor_commit: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReadingCursorIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReadingProgress"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_recap: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameRecap"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_reveal: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RevealIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameEvent"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_request_roll: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RollRequestIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_cancel_roll: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_roll: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RollIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_rules_read: {
        parameters: {
            query: {
                path: string;
            };
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RuleTextOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_rules_search: {
        parameters: {
            query: {
                q: string;
            };
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RuleTextOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_scene: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SceneIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    access_invite: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
                seat_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["InviteIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["InviteOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_seat_model: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
                seat_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ModelIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_seat_note: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
                seat_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["NotebookIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_assign: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
                seat_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["OccupantIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_state: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["StateIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_transcript: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Viewer-scoped complete Markdown transcript. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "text/markdown": string;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    games_whisper: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["WhisperIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameEvent"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    game_search_world: {
        parameters: {
            query: {
                q: string;
            };
            header?: never;
            path: {
                game_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LibraryEntry"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    game_read_world: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                document_id: string;
                game_id: string;
                snapshot_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SourceDocumentOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    health_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
        };
    };
    access_invite_delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                invite_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    access_invite_preview: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                token: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["InvitePreviewOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    access_claim: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                token: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ClaimIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ClaimOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    access_me: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MeOut"];
                };
            };
        };
    };
    media_upload_global: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_media_upload_global"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    media_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                asset_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    media_delete: {
        parameters: {
            query?: {
                purge?: boolean;
            };
            header?: never;
            path: {
                asset_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    media_update: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                asset_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MediaPatch"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    media_content: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                asset_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    media_references: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                asset_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["References"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    media_gc: {
        parameters: {
            query?: {
                dry_run?: boolean;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GcReport"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    media_image: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                key: string;
                variant: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The WebP rendition */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "image/webp": unknown;
                };
            };
            /** @description The client already holds this rendition */
            304: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    settings_models: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    }[];
                };
            };
        };
    };
    play_open: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                version_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["GameIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GameDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    play_lobby: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                version_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LobbyOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    modules_export_package: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                version_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    modules_list: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModuleListItem"][];
                };
            };
        };
    };
    modules_create: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ModuleIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModuleWorkspaceOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    modules_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                module_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModuleWorkspaceOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    modules_delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                module_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    modules_update: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                module_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ModulePatch"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModuleWorkspaceOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    authoring_module_generate: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                module_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["GenerateIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Proposal"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    authoring_module_proposals_list: {
        parameters: {
            query?: {
                status?: ("pending" | "applied" | "rejected") | null;
            };
            header?: never;
            path: {
                module_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Proposal"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    authoring_module_sessions_list: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                module_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AuthoringSession"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    authoring_module_sessions_create: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                module_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SessionIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AuthoringSession"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    module_preview_front_page: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                module_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModuleFrontPageOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    module_reference_document: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                module_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReferenceIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EntityOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    module_restore_source: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                document_id: string;
                module_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EntityOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    module_world_resources: {
        parameters: {
            query?: {
                q?: string;
            };
            header?: never;
            path: {
                module_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LibraryEntry"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    module_source_document: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                document_id: string;
                module_id: string;
                snapshot_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EntityOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    modules_versions: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                module_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModuleVersionOut"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    modules_save_version: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                module_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["VersionIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModuleVersionOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    modules_import_package: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_modules_import_package"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModuleWorkspaceOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    play_library: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LibraryOut"];
                };
            };
        };
    };
    play_install_sample: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                name: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SampleOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    rules_list: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Rule"][];
                };
            };
        };
    };
    rules_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                system: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Rule"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    rules_update: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                system: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RuleSaveIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Rule"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    rules_ai_test: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                system: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RuleAiTestIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RuleAiTestOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    rules_calculate: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                system: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RuleCalcIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RuleCalcOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    rules_import: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_rules_import"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Rule"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    settings_agent_loop_update: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AgentLoopSetting"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AgentLoopDto"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    settings_model_catalog: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelCatalogOut"];
                };
            };
        };
    };
    settings_model_catalog_refresh: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelCatalogOut"];
                };
            };
        };
    };
    settings_model_defaults: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelDefaultsOut"];
                };
            };
        };
    };
    settings_model_defaults_update: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ModelDefaults"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelDefaultsOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    settings_policy: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PolicyOut"];
                };
            };
        };
    };
    settings_preferences: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PreferencesConfig"];
                };
            };
        };
    };
    settings_preferences_update: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": {
                    [key: string]: unknown;
                };
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PreferencesConfig"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    settings_providers: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
        };
    };
    settings_providers_update: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ProvidersIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    settings_providers_test: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                name: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    settings_usage: {
        parameters: {
            query?: {
                game?: string | null;
                job?: string | null;
                limit?: number;
                period?: ("week" | "month") | null;
                seat?: string | null;
                world?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    worlds_list: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WorldDetail"][];
                };
            };
        };
    };
    worlds_create: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["WorldIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["World"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    worlds_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WorldWorkspaceOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    worlds_delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    worlds_update: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["WorldPatch"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["World"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    authoring_generate: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["GenerateIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Proposal"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    authoring_proposals_list: {
        parameters: {
            query?: {
                status?: ("pending" | "applied" | "rejected") | null;
            };
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Proposal"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    authoring_sessions_list: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AuthoringSession"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    authoring_sessions_create: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SessionIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AuthoringSession"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    worlds_document_directory: {
        parameters: {
            query?: {
                attributes_first?: boolean;
            };
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DocumentDirectoryEntry"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    worlds_document_search: {
        parameters: {
            query: {
                q: string;
            };
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DocumentSearchHit"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    worlds_entities: {
        parameters: {
            query?: {
                doc_type?: string | null;
                q?: string | null;
            };
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EntityOut"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    worlds_entities_create: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["EntityIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EntityOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    markdown_import_commit: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MarkdownImportCommitIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MarkdownImportOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    markdown_export: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    markdown_import_preview: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MarkdownImportIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MarkdownImportPreviewOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    worlds_fork: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ForkIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["World"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    worlds_knowledge_preview: {
        parameters: {
            query?: {
                entity_id?: string | null;
            };
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["KnowledgePageOut"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    media_list: {
        parameters: {
            query?: {
                cursor?: string | null;
                kind?: string | null;
                limit?: number;
                q?: string | null;
                role?: string | null;
                status?: string | null;
            };
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    media_upload: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_media_upload"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
}

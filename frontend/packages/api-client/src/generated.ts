export interface paths {
    "/api/v1/acts/{act_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Act */
        get: operations["acts_get"];
        put?: never;
        post?: never;
        /** Discard Act */
        delete: operations["acts_delete"];
        options?: never;
        head?: never;
        /** Patch Act */
        patch: operations["acts_update"];
        trace?: never;
    };
    "/api/v1/acts/{act_id}/annotations": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Create Annotation */
        post: operations["curation_annotations_create"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/acts/{act_id}/candidates": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Candidates */
        get: operations["curation_candidates"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/acts/{act_id}/commit": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Commit */
        post: operations["acts_commit"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/acts/{act_id}/directions/suggest": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Suggest */
        post: operations["acts_suggest"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/acts/{act_id}/narration": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Narrate */
        post: operations["acts_narrate"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/acts/{act_id}/quote": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Quote */
        post: operations["acts_quote"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/acts/{act_id}/redo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Redo */
        post: operations["acts_redo"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/acts/{act_id}/redraft": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Redraft */
        post: operations["timeline_redraft"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/acts/{act_id}/reminders": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Reminders */
        get: operations["insight_reminders"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/acts/{act_id}/requests": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Requests */
        get: operations["subchannels_requests"];
        put?: never;
        /** Create Request */
        post: operations["subchannels_request_create"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/acts/{act_id}/runs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Start Run */
        post: operations["acts_run"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/acts/{act_id}/sub-channels": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Sub Channels */
        get: operations["subchannels_list"];
        put?: never;
        /** Open Sub */
        post: operations["subchannels_create"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/acts/{act_id}/summary": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Regenerate Summary */
        post: operations["acts_summarize"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/agent-loops": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Agent Loops
         * @description 跑工具循环的 harness 目录（设置页的运行引擎）：含本机登录 / 钥匙探测，不发模型请求。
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
         * @description 每个角色一份全局模板：模型、系统提示词、缺省工具、运行引擎、harness 能力。剧本里的档案在它之上覆盖。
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
    "/api/v1/annotations/{annotation_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Update Annotation */
        patch: operations["curation_annotations_update"];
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
    "/api/v1/branches/{branch_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Update Branch */
        patch: operations["timeline_branch_update"];
        trace?: never;
    };
    "/api/v1/branches/{branch_id}/acts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Open Act */
        post: operations["acts_create"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/branches/{branch_id}/advance": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Advance */
        post: operations["acts_advance"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/branches/{branch_id}/lineage": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Lineage */
        get: operations["timeline_lineage"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/candidates/{candidate_id}/adopt": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Adopt */
        post: operations["curation_adopt"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/candidates/{candidate_id}/discard": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Discard */
        post: operations["curation_discard"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Channels */
        get: operations["channels_list"];
        put?: never;
        /** Create Channel */
        post: operations["channels_create"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Channel */
        get: operations["channels_get"];
        put?: never;
        post?: never;
        /** Archive Channel */
        delete: operations["channels_delete"];
        options?: never;
        head?: never;
        /** Update Channel */
        patch: operations["channels_update"];
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/agent-traces": {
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
    "/api/v1/channels/{channel_id}/agents": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Agents */
        get: operations["agents_list"];
        /** Upsert Agent */
        put: operations["agents_upsert"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/agents/{profile_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Reset Agent */
        delete: operations["agents_reset"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/agents/invoke": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Invoke Agent
         * @description 试调用：不落事件，只写一条 dry_run 的调用记录。
         */
        post: operations["agents_invoke"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/annotations": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Annotations */
        get: operations["curation_annotations"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/branches": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Create Branch */
        post: operations["timeline_branch"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/canon": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Set Canon */
        put: operations["timeline_canon"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/compare": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Compare */
        get: operations["insight_compare"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/conflicts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Conflicts */
        get: operations["curation_conflicts"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/diagnostics": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Diagnostics */
        get: operations["insight_diagnostics"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/event-graph": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Event Graph
         * @description 当前线（包含草稿）的可见事件图；先后 / 参与 / 明确关系分别表达，不推断因果。
         */
        get: operations["channels_event_graph"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/fold": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Fold */
        post: operations["insight_fold"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/invites": {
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
    "/api/v1/channels/{channel_id}/permissions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Permissions */
        get: operations["channels_permissions"];
        /** Put Permissions */
        put: operations["channels_permissions_update"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/screen": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Screen
         * @description 事件流（稿纸）。角色视图走 ``visible_events``——服务端裁决（INV-1、A9）。
         */
        get: operations["channels_screen"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/seats": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Seats */
        get: operations["channels_seats"];
        put?: never;
        /** Add Seat */
        post: operations["channels_seats_create"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/settings": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Settings */
        get: operations["channels_settings"];
        /** Put Settings */
        put: operations["channels_settings_update"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/slots": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Slots */
        get: operations["media_slots"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/theme": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Story Theme */
        get: operations["themes_story_get"];
        /** Update Story Theme */
        put: operations["themes_story_update"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/theme/apply": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Apply Story Theme */
        post: operations["themes_story_apply"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/theme/generate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Generate Story Theme */
        post: operations["themes_story_generate"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/timeline": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Timeline */
        get: operations["timeline_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/usage": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Channel Usage */
        get: operations["channels_usage"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/voice-lines": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Voice Lines
         * @description 这些幕里每条可配音记录的配音状态；角色视图只含自己在受众里的记录。
         */
        get: operations["voice_lines"];
        put?: never;
        /**
         * Enqueue Voice Lines
         * @description ``dry_run`` 只报价（零模型调用）；否则排队并启动这个剧本的配音任务（202）。
         */
        post: operations["voice_lines_enqueue"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/voice-lines/{event_id}/audio": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Voice Line Audio
         * @description 一条记录当前的配音。可见性按那条记录的受众快照裁决，与稿纸一致；配音素材本身不挂绑定。
         */
        get: operations["voice_line_audio"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/channels/{channel_id}/voice-lines/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cancel Voice Lines */
        post: operations["voice_lines_cancel"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/conflicts/{conflict_id}/resolve": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Resolve */
        post: operations["curation_resolve"];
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
        /** Archive Entity */
        delete: operations["entities_delete"];
        options?: never;
        head?: never;
        /** Update Entity */
        patch: operations["entities_update"];
        trace?: never;
    };
    "/api/v1/exports": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Create Export */
        post: operations["transfer_export"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/exports/{export_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Export */
        get: operations["transfer_export_get"];
        put?: never;
        post?: never;
        /** Delete Export */
        delete: operations["transfer_export_delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/exports/{export_id}/download": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Download */
        get: operations["transfer_download"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/exports/{export_id}/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Preview */
        get: operations["transfer_preview"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/facts/{fact_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Fact */
        get: operations["facts_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/facts/{fact_id}/illustrations": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Illustrations */
        get: operations["media_illustrations"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/facts/{fact_id}/knowledge": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Patch Knowledge */
        patch: operations["facts_knowledge"];
        trace?: never;
    };
    "/api/v1/facts/{fact_id}/pick": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Pick */
        post: operations["facts_pick"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/facts/{fact_id}/promote": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Promote */
        post: operations["facts_promote"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/facts/{fact_id}/retract": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Retract Fact */
        post: operations["facts_retract"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/facts/{fact_id}/revise": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Revise Fact */
        post: operations["facts_revise"];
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
    "/api/v1/imports/{import_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Import */
        get: operations["transfer_import_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/{import_id}/accept": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Accept */
        post: operations["transfer_accept"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/{import_id}/reject": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Reject */
        post: operations["transfer_reject"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/{import_id}/resume": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Resume */
        post: operations["transfer_resume"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/module": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Import Module */
        post: operations["transfer_import_module"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/novel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Import Novel
         * @description 小说/世界资料复用可恢复的分块导入，抽取提示与原始资料类型随 job 持久化。
         */
        post: operations["transfer_import_novel"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/rulebook": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Import Rulebook */
        post: operations["transfer_import_rulebook"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/script": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Import Script */
        post: operations["transfer_import_script"];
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
        /** Patch Media */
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
        /** Media Content */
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
    "/api/v1/media/bindings/{binding_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Unbind */
        delete: operations["media_unbind"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/media/bindings/{binding_id}/knowledge": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Binding Knowledge */
        patch: operations["media_binding_knowledge"];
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
        /** Gc */
        post: operations["media_gc"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/media/generations/{job_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Generation */
        get: operations["media_generation_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/media/generations/{job_id}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cancel Generation */
        post: operations["media_generation_cancel"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/media/models": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Media Models */
        get: operations["media_models"];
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
    "/api/v1/reminders/{reminder_id}/dismiss": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Dismiss */
        post: operations["insight_dismiss"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/reminders/{reminder_id}/use": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Use
         * @description 先 UseReminder，再把提醒文本附到方向（rehearsal.AppendDirectionHint）。
         */
        post: operations["insight_use"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/runs/{run_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Run */
        get: operations["acts_run_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/runs/{run_id}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cancel Run */
        post: operations["acts_cancel"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/runs/{run_id}/human-turn": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Human Turn */
        post: operations["acts_human_turn"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/runs/{run_id}/skip-turn": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Skip Turn */
        post: operations["acts_skip_turn"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/samples": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Samples */
        get: operations["health_samples"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/samples/{name}/install": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Install */
        post: operations["health_install"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/seats/{seat_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Delete Seat */
        delete: operations["channels_seats_delete"];
        options?: never;
        head?: never;
        /** Change Occupant */
        patch: operations["channels_seats_update"];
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
         * @description 换全局运行引擎：立即生效（下一次调用起），重启后仍在。未安装的引擎直接拒绝；没登录只在界面提示。
         */
        put: operations["settings_agent_loop_update"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/settings/media-routing": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Media Routing */
        get: operations["settings_media_routing"];
        /** Put Media Routing */
        put: operations["settings_media_routing_update"];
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
         * @description 文本模型目录的资料来历（价格、上下文与能力来自 models.dev）。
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
         * @description 从 models.dev 拉取最新模型资料：一次公开 GET，不带任何用户数据；失败时目录保持不变（E_PROVIDER_UNAVAILABLE）。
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
         * @description 没有 Agent 指定模型时用的缺省模型（D-057：llm 层只管提供方与密钥，模型在这里与 Agent 页面上选）。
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
        /**
         * Get Providers
         * @description 同名同端点合并；不同端点按类型保留，避免保存媒体配置覆盖文字端点。
         */
        get: operations["settings_providers"];
        /**
         * Put Providers
         * @description 请求体不进日志（含明文密钥）。按 kinds 分发给两个网关的设置服务。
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
    "/api/v1/style-presets/{preset_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Delete Style */
        delete: operations["media_styles_delete"];
        options?: never;
        head?: never;
        /** Update Style */
        patch: operations["media_styles_update"];
        trace?: never;
    };
    "/api/v1/sub-channels/{sub_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Sub */
        get: operations["subchannels_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/sub-channels/{sub_id}/close": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Close Sub */
        post: operations["subchannels_close"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/sub-channels/{sub_id}/messages": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Post Message */
        post: operations["subchannels_message"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/sub-channels/{sub_id}/run": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Run Sub */
        post: operations["subchannels_run"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/tasks/{task_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Task */
        get: operations["acts_task_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/tasks/{task_id}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cancel Task */
        post: operations["acts_task_cancel"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/themes/templates": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Templates */
        get: operations["themes_templates_list"];
        put?: never;
        /** Create Template */
        post: operations["themes_templates_create"];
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
    "/api/v1/voice-profiles/{profile_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Delete Voice Profile */
        delete: operations["voice_profile_delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/work-versions/{version_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Version */
        get: operations["publications_version_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/work-versions/{version_id}/use": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Use */
        post: operations["publications_use"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/work-versions/{version_id}/withdraw": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Withdraw */
        post: operations["publications_withdraw"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/works": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Works */
        get: operations["publications_list"];
        put?: never;
        /** Create Work */
        post: operations["publications_create"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/works/{work_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Work */
        get: operations["publications_work_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/works/{work_id}/versions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Publish Version */
        post: operations["publications_version_create"];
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
    "/api/v1/worlds/{world_id}/diagnostics/dead-facts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Dead Facts */
        get: operations["insight_dead_facts"];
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
    "/api/v1/worlds/{world_id}/facts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Facts */
        get: operations["facts_list"];
        put?: never;
        /** Create Fact */
        post: operations["facts_create"];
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
    "/api/v1/worlds/{world_id}/graph": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Graph */
        get: operations["worlds_graph"];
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
    "/api/v1/worlds/{world_id}/media/bindings": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Bindings */
        get: operations["media_bindings"];
        put?: never;
        /** Bind */
        post: operations["media_bind"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/worlds/{world_id}/media/generations": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Generations */
        get: operations["media_generations"];
        put?: never;
        /** Generate */
        post: operations["media_generate"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/worlds/{world_id}/media/prompt-draft": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Prompt Draft */
        post: operations["media_draft"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/worlds/{world_id}/style-presets": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Styles */
        get: operations["media_styles"];
        put?: never;
        /** Create Style */
        post: operations["media_styles_create"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/worlds/{world_id}/style-presets/default": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Default Style */
        put: operations["media_styles_default"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/worlds/{world_id}/voice-profiles": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Voice Profiles */
        get: operations["voice_profiles"];
        /** Save Voice Profile */
        put: operations["voice_profile_save"];
        post?: never;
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
        /** ActPatch */
        ActPatch: {
            direction?: components["schemas"]["DirectionIn"] | null;
            /** Is Key Act */
            is_key_act?: boolean | null;
            /** Present Seat Ids */
            present_seat_ids?: string[] | null;
            scene?: components["schemas"]["SceneIn"] | null;
            /** Title */
            title?: string | null;
        };
        /** AdoptIn */
        AdoptIn: {
            knowledge?: components["schemas"]["KnowledgeIn"] | null;
            /** Layer */
            layer?: ("world" | "channel") | null;
            /** Presentation */
            presentation?: ("boxed" | "gm_notes") | null;
            /** Target Branch Id */
            target_branch_id?: string | null;
        };
        /** AdvanceIn */
        AdvanceIn: {
            /**
             * Acts
             * @default 1
             */
            acts: number;
            /**
             * Auto Commit
             * @default true
             */
            auto_commit: boolean;
            /** Budget Usd Micros */
            budget_usd_micros?: number | null;
            /**
             * Dry Run
             * @default false
             */
            dry_run: boolean;
        };
        /**
         * AgentLoopDto
         * @description 设置页的运行引擎：都有哪些 harness、装没装、此刻能不能跑、是不是全局缺省。
         */
        AgentLoopDto: {
            /**
             * Active
             * @description 是否为全局运行引擎（agents.loop；设置页存过的值优先）
             * @default false
             */
            active: boolean;
            /**
             * Auth
             * @description 凭据来源：gateway = 经文本服务；api_key = 已配置的 API 密钥；login = 本机命令行登录
             */
            auth?: ("gateway" | "api_key" | "login") | null;
            /**
             * Available
             * @description 内置恒真；SDK 实现取决于可选依赖是否已安装，命令行实现取决于本机能否找到对应的命令行
             */
            available: boolean;
            /**
             * Command
             * @description 驱动的本机命令行（如 kimi、opencode）；None = 不需要
             */
            command?: string | null;
            /** Description */
            description: string;
            /**
             * Detail
             * @description 给界面的一句状态说明（不含账号信息）
             * @default
             */
            detail: string;
            /**
             * Extra
             * @description 未安装时需要补的可选依赖，如 fireside-agents[claude]
             */
            extra?: string | null;
            /**
             * Model Format
             * @description Agent 模板里给这个引擎指定模型时的格式提示
             */
            model_format?: string | null;
            /**
             * Name
             * @enum {string}
             */
            name: "pydantic_ai" | "claude_sdk" | "codex" | "kimi_code" | "opencode" | "antigravity";
            /**
             * Ready
             * @description 此刻能不能跑：内置看文本服务有无可用模型，SDK 实现看本机登录 / API 密钥；null = 探测不出
             */
            ready?: boolean | null;
            /** Title */
            title: string;
        };
        /**
         * AgentLoopSetting
         * @description 全局运行引擎（设置页的开关）；存进 settings 表，启动时覆盖配置文件里的 agents.loop。
         */
        AgentLoopSetting: {
            /**
             * Loop
             * @enum {string}
             */
            loop: "pydantic_ai" | "claude_sdk" | "codex" | "kimi_code" | "opencode" | "antigravity";
        };
        /** AgentProfileDto */
        AgentProfileDto: {
            /** Channel Id */
            channel_id: string;
            /**
             * Effective Model
             * @description 实际使用的模型；null = 设置页的默认模型
             */
            effective_model?: string | null;
            /**
             * Effective System Prompt
             * @description 最终系统提示词（基础指令 → 角色模板 → 本档案）
             * @default
             */
            effective_system_prompt: string;
            /**
             * Effective Tools
             * @description 实际会提供给角色的工具（模板 ⊕ 档案）
             */
            effective_tools?: string[];
            /** Id */
            id: string;
            /**
             * Instructions
             * @default
             */
            instructions: string;
            /**
             * Key Act Model
             * @description 本剧本覆盖的关键幕模型；null = 沿用 Agent 模板
             */
            key_act_model?: string | null;
            /** Max Tool Calls */
            max_tool_calls: number;
            /**
             * Model
             * @description 本剧本覆盖的模型；null = 跟角色模板
             */
            model?: string | null;
            monologue: components["schemas"]["MonologuePolicyDto"];
            /** Persisted */
            persisted: boolean;
            /**
             * Role
             * @enum {string}
             */
            role: "actor" | "director" | "narrator" | "summarizer" | "direction_assistant" | "driver" | "authoring_assistant";
            /** Seat Id */
            seat_id?: string | null;
            /**
             * Style
             * @default
             */
            style: string;
            /**
             * Tools
             * @description 档案里写的工具；空 = 角色默认
             */
            tools?: string[];
            /** Updated At */
            updated_at?: string | null;
            /** Version */
            version: number;
            /**
             * Worldview
             * @default
             */
            worldview: string;
        };
        /** AgentProfileIn */
        AgentProfileIn: {
            /** Instructions */
            instructions?: string | null;
            /**
             * Key Act Model
             * @description 覆盖模板的关键幕模型；空串 = 恢复沿用模板
             */
            key_act_model?: string | null;
            /** Max Tool Calls */
            max_tool_calls?: number | null;
            /**
             * Model
             * @description 覆盖模板的模型；空串 = 回到跟模板
             */
            model?: string | null;
            monologue?: components["schemas"]["MonologuePolicyDto"] | null;
            /**
             * Role
             * @enum {string}
             */
            role: "actor" | "director" | "narrator" | "summarizer" | "direction_assistant" | "driver";
            /** Seat Id */
            seat_id?: string | null;
            /** Style */
            style?: string | null;
            /** Tools */
            tools?: string[] | null;
            /** Worldview */
            worldview?: string | null;
        };
        /** AgentTemplateDto */
        AgentTemplateDto: {
            /**
             * Effective Tools
             * @description 没有档案覆盖时实际提供的工具
             */
            effective_tools: string[];
            harness: components["schemas"]["HarnessSettings"];
            /** Key Act Model */
            key_act_model: string | null;
            /**
             * Loop
             * @description 跑工具循环的 harness；None = 跟全局配置 agents.loop
             */
            loop?: ("pydantic_ai" | "claude_sdk" | "codex" | "kimi_code" | "opencode" | "antigravity") | null;
            /** Model */
            model: string | null;
            /**
             * Role
             * @enum {string}
             */
            role: "actor" | "director" | "narrator" | "summarizer" | "direction_assistant" | "driver" | "authoring_assistant";
            /**
             * Skills Available
             * @description 这个角色能用的技能（内置 + $FIRESIDE_HOME/skills）
             */
            skills_available: components["schemas"]["SkillDto"][];
            /** System Prompt */
            system_prompt: string;
            /**
             * Tools
             * @description 默认工具；空 = 内置默认
             */
            tools: string[];
            /** Updated At */
            updated_at?: string | null;
            /** Version */
            version: number;
        };
        /**
         * AgentTemplateIn
         * @description 角色模板的部分更新。``model`` / ``key_act_model`` / ``loop`` 传空串 = 回到缺省。
         */
        AgentTemplateIn: {
            harness?: components["schemas"]["HarnessSettingsIn"] | null;
            /** Key Act Model */
            key_act_model?: string | null;
            /**
             * Loop
             * @description 运行引擎；空串 / null = 回到跟全局配置；未知或未安装会被拒绝
             */
            loop?: string | null;
            /** Model */
            model?: string | null;
            /** System Prompt */
            system_prompt?: string | null;
            /** Tools */
            tools?: string[] | null;
        };
        /** AgentTraceDto */
        AgentTraceDto: {
            /** Act Id */
            act_id?: string | null;
            context?: components["schemas"]["TraceContextDto"] | null;
            /**
             * Cost Usd Micros
             * @default 0
             */
            cost_usd_micros: number;
            /**
             * Dry Run
             * @default false
             */
            dry_run: boolean;
            /**
             * Ended At
             * Format: date-time
             */
            ended_at: string;
            /** Error */
            error?: string | null;
            /** Id */
            id: string;
            /** Inner Monologues */
            inner_monologues?: string[];
            /**
             * Messages
             * @description 所选运行引擎的消息转录（思考片段按 agents.keep_thinking 保留）
             */
            messages?: {
                [key: string]: unknown;
            }[] | null;
            /**
             * Outcome
             * @enum {string}
             */
            outcome: "ok" | "failed" | "cancelled";
            /** Output */
            output?: {
                [key: string]: unknown;
            } | null;
            /** Profile Id */
            profile_id?: string | null;
            /** Profile Version */
            profile_version?: number | null;
            /** Purpose */
            purpose: string;
            /**
             * Requests
             * @default 0
             */
            requests: number;
            /**
             * Role
             * @enum {string}
             */
            role: "actor" | "director" | "narrator" | "summarizer" | "direction_assistant" | "driver" | "authoring_assistant";
            /** Run Id */
            run_id?: string | null;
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
            /** Act Id */
            act_id?: string | null;
            /**
             * Cost Usd Micros
             * @default 0
             */
            cost_usd_micros: number;
            /**
             * Dry Run
             * @default false
             */
            dry_run: boolean;
            /**
             * Ended At
             * Format: date-time
             */
            ended_at: string;
            /** Error */
            error?: string | null;
            /** Id */
            id: string;
            /** Inner Monologues */
            inner_monologues?: string[];
            /**
             * Outcome
             * @enum {string}
             */
            outcome: "ok" | "failed" | "cancelled";
            /** Profile Id */
            profile_id?: string | null;
            /** Profile Version */
            profile_version?: number | null;
            /** Purpose */
            purpose: string;
            /**
             * Requests
             * @default 0
             */
            requests: number;
            /**
             * Role
             * @enum {string}
             */
            role: "actor" | "director" | "narrator" | "summarizer" | "direction_assistant" | "driver" | "authoring_assistant";
            /** Run Id */
            run_id?: string | null;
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
        /** AnnotationIn */
        AnnotationIn: {
            /**
             * Kind
             * @default thread
             * @enum {string}
             */
            kind: "thread" | "note";
            /** Refs */
            refs?: {
                [key: string]: string[];
            };
            /** Text */
            text: string;
        };
        /** AnnotationPatch */
        AnnotationPatch: {
            /** Resolved Act Id */
            resolved_act_id?: string | null;
            /** Status */
            status?: ("open" | "resolved") | null;
            /** Text */
            text?: string | null;
        };
        /** ApplyIn */
        ApplyIn: {
            /** Expected Revision */
            expected_revision?: number | null;
            /** Operation Indexes */
            operation_indexes?: number[] | null;
        };
        /** AssetPatch */
        AssetPatch: {
            /** Caption */
            caption?: string | null;
            /** License Note */
            license_note?: string | null;
            /** Role */
            role?: string | null;
            /** Tags */
            tags?: string[] | null;
            /** Title */
            title?: string | null;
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
        };
        /** AuthoringMessageIn */
        AuthoringMessageIn: {
            /** Content */
            content: string;
            /** Context Entity Id */
            context_entity_id?: string | null;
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
            /**
             * Loop
             * @default pydantic_ai
             * @enum {string}
             */
            loop: "pydantic_ai" | "claude_sdk" | "codex" | "kimi_code" | "opencode" | "antigravity";
            /** Model */
            model?: string | null;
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
        /** BeforeState */
        BeforeState: {
            /** Aliases */
            aliases?: string[] | null;
            /** Description */
            description?: string | null;
            knowledge?: components["schemas"]["KnowledgeDraft"] | null;
            /** Name */
            name?: string | null;
            profile?: components["schemas"]["ProfileDraft"] | null;
            /** Statement */
            statement?: string | null;
            /** Summary */
            summary?: string | null;
        };
        /** BindIn */
        BindIn: {
            /** Asset Id */
            asset_id: string;
            knowledge?: components["schemas"]["KnowledgeIn"] | null;
            /**
             * Slot
             * @enum {string}
             */
            slot: "cover" | "scene" | "bgm" | "ambience" | "gallery" | "illustration";
            /**
             * Sort Order
             * @default 0
             */
            sort_order: number;
            /** Target */
            target: {
                [key: string]: string;
            };
        };
        /** BindingKnowledgeIn */
        BindingKnowledgeIn: {
            knowledge: components["schemas"]["KnowledgeIn"];
        };
        /** Body_media_upload */
        Body_media_upload: {
            /** Caption */
            caption?: string | null;
            /** File */
            file: string;
            /** License Note */
            license_note?: string | null;
            /** Role */
            role?: string | null;
            /** Tags */
            tags?: string | null;
            /** Title */
            title?: string | null;
        };
        /** Body_media_upload_global */
        Body_media_upload_global: {
            /** File */
            file: string;
            /** Title */
            title?: string | null;
        };
        /** Body_transfer_import_module */
        Body_transfer_import_module: {
            /** File */
            file: string;
            /** Into World Id */
            into_world_id?: string | null;
        };
        /** Body_transfer_import_novel */
        Body_transfer_import_novel: {
            /** File */
            file: string;
            /** Into World Id */
            into_world_id?: string | null;
            /** Name */
            name?: string | null;
        };
        /** Body_transfer_import_rulebook */
        Body_transfer_import_rulebook: {
            /** File */
            file: string;
            /** Into World Id */
            into_world_id?: string | null;
            /** Name */
            name?: string | null;
        };
        /** Body_transfer_import_script */
        Body_transfer_import_script: {
            /** File */
            file: string;
            /** Title */
            title?: string | null;
            /** World Id */
            world_id?: string | null;
        };
        /** BranchIn */
        BranchIn: {
            /** From Act Id */
            from_act_id: string;
            /** Name */
            name?: string | null;
        };
        /** BranchPatch */
        BranchPatch: {
            /** Name */
            name?: string | null;
            /** Status */
            status?: ("active" | "abandoned") | null;
        };
        /** CanonIn */
        CanonIn: {
            /** Branch Id */
            branch_id: string;
        };
        /** Capabilities */
        Capabilities: {
            web_search: components["schemas"]["SearchCapabilities"];
        };
        /** ChannelIn */
        ChannelIn: {
            /** Permissions */
            permissions?: {
                [key: string]: unknown;
            } | null;
            /**
             * Preset
             * @default screenwriter
             */
            preset: ("screenwriter" | "trpg" | "custom") | null;
            /** Seats */
            seats?: components["schemas"]["SeatIn"][];
            /** Settings */
            settings?: {
                [key: string]: unknown;
            } | null;
            /** Theme Template Id */
            theme_template_id?: string | null;
            /** Title */
            title: string;
            /** World Id */
            world_id: string;
        };
        /** ChannelPatch */
        ChannelPatch: {
            /** Status */
            status?: ("active" | "completed" | "archived") | null;
            /** Title */
            title?: string | null;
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
            kind: "world" | "entity" | "fact" | "web" | "document" | "story";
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
        /** CloseIn */
        CloseIn: {
            /** Action Phrase */
            action_phrase?: string | null;
            /** Cue */
            cue?: string | null;
        };
        /** ContextSectionDto */
        ContextSectionDto: {
            /**
             * Note
             * @default
             */
            note: string;
            /** Text */
            text: string;
            /** Title */
            title: string;
            /**
             * Tokens
             * @default 0
             */
            tokens: number;
        };
        /** CreatedOut */
        CreatedOut: {
            version: components["schemas"]["VersionOut"];
            work: components["schemas"]["WorkOut"];
        };
        /** DefaultStyleIn */
        DefaultStyleIn: {
            /** Style Preset Id */
            style_preset_id?: string | null;
        };
        /** DirectionIn */
        DirectionIn: {
            /** Axis */
            axis?: ("information" | "agency" | "life" | "outcome" | "cost" | "none") | null;
            /**
             * Granularity
             * @default intent
             * @enum {string}
             */
            granularity: "intent" | "scene";
            /** Placeholders */
            placeholders?: components["schemas"]["PlaceholderIn"][];
            /** Text */
            text: string;
        };
        /** DraftIn */
        DraftIn: {
            /** Act Id */
            act_id?: string | null;
            /** Entity Id */
            entity_id?: string | null;
            /** Include Fact Ids */
            include_fact_ids?: string[];
            /**
             * Polish
             * @default false
             */
            polish: boolean;
            /** Purpose */
            purpose: string;
            /** Style Preset Id */
            style_preset_id?: string | null;
            /** Text */
            text?: string | null;
        };
        /** EntityIn */
        EntityIn: {
            /** Aliases */
            aliases?: string[];
            /** Attributes */
            attributes?: {
                [key: string]: unknown;
            };
            /**
             * Kind
             * @enum {string}
             */
            kind: "character" | "place" | "item" | "faction" | "concept";
            /** Name */
            name: string;
            profile?: components["schemas"]["ProfileIn"] | null;
            /**
             * Summary
             * @default
             */
            summary: string;
        };
        /** EntityPatch */
        EntityPatch: {
            /** Aliases */
            aliases?: string[] | null;
            /** Attributes */
            attributes?: {
                [key: string]: unknown;
            } | null;
            /** Avatar Ref */
            avatar_ref?: string | null;
            /**
             * Clear Avatar
             * @default false
             */
            clear_avatar: boolean;
            /** Name */
            name?: string | null;
            profile?: components["schemas"]["ProfileIn"] | null;
            /** Summary */
            summary?: string | null;
        };
        /**
         * ErrorCode
         * @enum {string}
         */
        ErrorCode: "E_VALIDATION" | "E_NOT_FOUND" | "E_VISIBILITY_DENIED" | "E_AUTH_REQUIRED" | "E_ACT_NOT_DRAFT" | "E_ACT_NOT_COMMITTED" | "E_IMMUTABLE" | "E_TIP_MOVED" | "E_THEME_CONFLICT" | "E_AUTHORING_CONFLICT" | "E_DRAFT_EXISTS" | "E_RUN_ACTIVE" | "E_RUN_NOT_AWAITING" | "E_SUMMARY_REQUIRED" | "E_PERMISSION_MATRIX" | "E_PARALLEL_LIMIT" | "E_SEAT_IN_USE" | "E_CANDIDATE_DECIDED" | "E_CONFLICT_RESOLVED" | "E_FACT_NOT_CHANNEL_LAYER" | "E_PROVIDER_UNAVAILABLE" | "E_PROVIDER_REJECTED" | "E_MODEL_OUTPUT_INVALID" | "E_BUDGET_EXCEEDED" | "E_INTERRUPTED" | "E_CANCELLED" | "E_IMPORT_POLICY" | "E_IMPORT_INVALID" | "E_EXPORT_FAILED" | "E_EXPORT_ACTIVE" | "E_STORAGE_LOCKED" | "E_PUBLICATION_DUPLICATE" | "E_PUBLICATION_WITHDRAWN" | "E_WORLD_IN_USE" | "E_PAYLOAD_TOO_LARGE" | "E_MEDIA_UNSUPPORTED" | "E_MEDIA_IN_USE" | "E_MEDIA_POLICY" | "E_MEDIA_CONTENT_MISSING" | "E_INTERNAL";
        /** EventGraphEdge */
        EventGraphEdge: {
            /** Event Id */
            event_id?: string | null;
            /** Id */
            id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "chronological" | "participation" | "relation";
            /** Label */
            label: string;
            /** Predicate */
            predicate?: string | null;
            /** Source */
            source: string;
            /** Target */
            target: string;
        };
        /** EventGraphMeta */
        EventGraphMeta: {
            /** Focus */
            focus: string | null;
            /** Hops */
            hops: number;
            /** Returned Edges */
            returned_edges: number;
            /** Returned Nodes */
            returned_nodes: number;
            /** Total Edges */
            total_edges: number;
            /** Total Nodes */
            total_nodes: number;
            /** Truncated */
            truncated: boolean;
        };
        /** EventGraphNode */
        EventGraphNode: {
            /** Act Id */
            act_id?: string | null;
            /** Avatar Ref */
            avatar_ref?: string | null;
            /** Depth */
            depth?: number | null;
            /** Entity Kind */
            entity_kind?: string | null;
            /** Event Id */
            event_id?: string | null;
            /** Event Kind */
            event_kind?: ("narration" | "speech" | "action" | "direction_note" | "degraded_summary" | "adjudication_process" | "adjudication_result" | "ooc" | "system" | "request" | "inner_monologue") | null;
            /** Id */
            id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "event" | "entity";
            /** Label */
            label: string;
            /** Seq */
            seq?: number | null;
            /** Text */
            text?: string | null;
        };
        /** EventGraphView */
        EventGraphView: {
            /** Branch Id */
            branch_id: string;
            /** Edges */
            edges: components["schemas"]["EventGraphEdge"][];
            meta: components["schemas"]["EventGraphMeta"];
            /** Nodes */
            nodes: components["schemas"]["EventGraphNode"][];
            /**
             * Schema Version
             * @default 1
             * @constant
             */
            schema_version: 1;
        };
        /** ExportIn */
        ExportIn: {
            /** Branch Id */
            branch_id?: string | null;
            /**
             * Format
             * @default json
             * @enum {string}
             */
            format: "json" | "bundle" | "markdown" | "html" | "pdf" | "foundry";
            /**
             * Kind
             * @enum {string}
             */
            kind: "module" | "script";
            /** Options */
            options?: {
                [key: string]: unknown;
            };
            /** World Id */
            world_id?: string | null;
        };
        /** FactIn */
        FactIn: {
            knowledge?: components["schemas"]["KnowledgeIn"] | null;
            /** Presentation */
            presentation?: ("boxed" | "gm_notes") | null;
            /** Statement */
            statement: string;
            structured?: components["schemas"]["TripleIn"] | null;
            /** Tags */
            tags?: string[];
        };
        /** FoldIn */
        FoldIn: {
            /** Branch Ids */
            branch_ids: string[];
        };
        /** ForkIn */
        ForkIn: {
            /**
             * Name
             * @default
             */
            name: string;
        };
        /** GcIn */
        GcIn: {
            /**
             * Dry Run
             * @default true
             */
            dry_run: boolean;
        };
        /** GenerateIn */
        GenerateIn: {
            /** Context Entity Id */
            context_entity_id?: string | null;
            /** Entity Id */
            entity_id?: string | null;
            /** Kind */
            kind?: ("character" | "place" | "item" | "faction" | "concept") | null;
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
        /** GenerationIn */
        GenerationIn: {
            /** Bind To */
            bind_to?: {
                [key: string]: unknown;
            } | null;
            /**
             * Count
             * @default 1
             */
            count: number;
            /** Draft */
            draft?: {
                [key: string]: unknown;
            } | null;
            /**
             * Dry Run
             * @default false
             */
            dry_run: boolean;
            /** Model */
            model?: string | null;
            /** Options */
            options?: {
                [key: string]: unknown;
            };
            /** Prompt */
            prompt: {
                [key: string]: unknown;
            };
            /** Purpose */
            purpose: string;
            /** Style Preset Id */
            style_preset_id?: string | null;
            /** Title Hint */
            title_hint?: string | null;
        };
        /**
         * HarnessSettings
         * @description pydantic-ai-harness 的能力开关（20-agents.md §4.8）。缺省全开。
         */
        HarnessSettings: {
            /**
             * Compact
             * @description 一回合内上下文逼近窗口时自动压缩（先清旧工具结果，仍超再摘要）
             * @default true
             */
            compact: boolean;
            /**
             * Compact Keep Messages
             * @description 摘要时保留最近几条消息原样不动
             * @default 8
             */
            compact_keep_messages: number;
            /**
             * Compact Keep Tool Pairs
             * @description 清理旧工具结果时保留最近几组调用
             * @default 3
             */
            compact_keep_tool_pairs: number;
            /**
             * Compact Target Fraction
             * @description 压缩目标：占模型上下文窗口的比例
             * @default 0.75
             */
            compact_target_fraction: number;
            /**
             * Skill Names
             * @description 只开放这些技能；None = 角色能用的全部
             */
            skill_names?: string[] | null;
            /**
             * Skills
             * @description 按需加载的技能（SKILL.md）：模型先只看名字与描述，需要时再加载正文
             * @default true
             */
            skills: boolean;
            /**
             * Spill
             * @description 超长的工具结果另存：只留预览与句柄，模型按需回读
             * @default true
             */
            spill: boolean;
            /**
             * Spill Over Chars
             * @description 工具结果超过这么多字符就另存
             * @default 8000
             */
            spill_over_chars: number;
            /**
             * Spill Preview Chars
             * @description 另存时留在上下文里的预览长度
             * @default 1000
             */
            spill_preview_chars: number;
        };
        /**
         * HarnessSettingsIn
         * @description 部分更新：只改传了的项；null 也当作不改（``skill_names: null`` 例外，表示开放全部技能）。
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
            /** Skill Names */
            skill_names?: string[] | null;
            /** Skills */
            skills?: boolean | null;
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
        /** HumanTurnIn */
        HumanTurnIn: {
            /** Action */
            action?: string | null;
            /** Seat Id */
            seat_id: string;
            /** Speech */
            speech?: string | null;
        };
        /** InviteIn */
        InviteIn: {
            /** Expires In Days */
            expires_in_days?: number | null;
            /** Seat Id */
            seat_id: string;
        };
        /** InvokeIn */
        InvokeIn: {
            /**
             * Act Id
             * @description 默认 = 正传上的草稿幕（没有草稿则用正传最新一幕）
             */
            act_id?: string | null;
            /** Seat Id */
            seat_id: string;
        };
        /** InvokeOut */
        InvokeOut: {
            /** Act Id */
            act_id: string;
            /** Context Tokens */
            context_tokens: number;
            /** Inner Monologues */
            inner_monologues: string[];
            output: components["schemas"]["TurnOutputDto"];
            /** Seat Id */
            seat_id: string;
            trace: components["schemas"]["AgentTraceSummaryDto"];
        };
        /** ItemsIn */
        ItemsIn: {
            /**
             * All
             * @default false
             */
            all: boolean;
            /** Item Ids */
            item_ids?: string[] | null;
        };
        /** KnowledgeDraft */
        KnowledgeDraft: {
            /**
             * Known By
             * @default []
             */
            known_by: string[];
            /**
             * Scope
             * @default common
             * @enum {string}
             */
            scope: "common" | "secret";
        };
        /** KnowledgeIn */
        KnowledgeIn: {
            /** Known By */
            known_by?: string[];
            /**
             * Scope
             * @default common
             * @enum {string}
             */
            scope: "common" | "secret";
        };
        /** KnowledgePatch */
        KnowledgePatch: {
            knowledge?: components["schemas"]["KnowledgeIn"] | null;
            /** Presentation */
            presentation?: ("boxed" | "gm_notes") | null;
            /** Tags */
            tags?: string[] | null;
        };
        /** ManualResultIn */
        ManualResultIn: {
            /** Actor Seat Id */
            actor_seat_id: string;
            /** Intent */
            intent: string;
            /** Success */
            success: boolean;
        };
        /** MessageIn */
        MessageIn: {
            /** Kind */
            kind?: string | null;
            result?: components["schemas"]["ManualResultIn"] | null;
            /** Seat Id */
            seat_id?: string | null;
            /** Text */
            text: string;
        };
        /** MessageResult */
        MessageResult: {
            message: components["schemas"]["AuthoringMessage"];
            proposal: components["schemas"]["Proposal"] | null;
            session: components["schemas"]["AuthoringSession"];
        };
        /**
         * Modality
         * @enum {string}
         */
        Modality: "image" | "audio";
        /** ModelCatalogOut */
        ModelCatalogOut: {
            /**
             * Fetched At
             * @description 模型资料取自 models.dev 的时间
             */
            fetched_at: string | null;
            /**
             * Models
             * @description 目录里的文本模型数
             */
            models: number;
            /**
             * Origin
             * @description snapshot = 随发行版附带的 models.dev 快照；cache = 在设置页手动更新过
             * @enum {string}
             */
            origin: "snapshot" | "cache";
            /**
             * Url
             * @description 模型资料来源
             */
            url: string;
        };
        /**
         * ModelDefaults
         * @description 设置页的缺省模型（settings 表 ``model_defaults``）。空串 = 自动：从有密钥的提供方里按目录分档挑一个。
         */
        ModelDefaults: {
            /**
             * Cheap
             * @description 分类、提炼等轻活用的模型
             * @default
             */
            cheap: string;
            /**
             * Default
             * @description 没有 Agent 指定模型时的缺省模型
             * @default
             */
            default: string;
            /**
             * Embed
             * @description 向量检索用的嵌入模型
             * @default
             */
            embed: string;
        };
        /** ModelDefaultsOut */
        ModelDefaultsOut: {
            /** @description 设置页里存的默认模型（空 = 自动） */
            configured: components["schemas"]["ModelDefaults"];
            /** @description 各槽位此刻实际会用的模型（空 = 没有可用的） */
            effective: components["schemas"]["ModelDefaults"];
            /**
             * Forced
             * @description 开发或流水线强制的模型（FIRESIDE_MODEL）；设了就压过一切
             */
            forced?: string | null;
        };
        /** MonologuePolicyDto */
        MonologuePolicyDto: {
            /**
             * Max Chars
             * @default 240
             */
            max_chars: number;
            /**
             * Mode
             * @default on_demand
             * @enum {string}
             */
            mode: "off" | "on_demand" | "every_turn";
        };
        /** OccupantIn */
        OccupantIn: {
            /**
             * Kind
             * @default agent
             * @enum {string}
             */
            kind: "agent" | "human" | "vacant";
            /** Persona Kind */
            persona_kind?: ("character" | "player") | null;
            /** Player Persona */
            player_persona?: {
                [key: string]: unknown;
            } | null;
            /** Principal Id */
            principal_id?: string | null;
        };
        /** OccupantPatch */
        OccupantPatch: {
            occupant: components["schemas"]["OccupantIn"];
        };
        /** OpenActIn */
        OpenActIn: {
            direction: components["schemas"]["DirectionIn"];
            /**
             * Is Key Act
             * @default false
             */
            is_key_act: boolean;
            /** Present Seat Ids */
            present_seat_ids: string[];
            scene?: components["schemas"]["SceneIn"] | null;
            /** Title */
            title?: string | null;
        };
        /** Operation */
        Operation: {
            /**
             * Action
             * @enum {string}
             */
            action: "create_entity" | "update_entity" | "create_fact" | "revise_fact" | "update_world";
            /** Aliases */
            aliases?: string[] | null;
            before?: components["schemas"]["BeforeState"] | null;
            /** Description */
            description?: string | null;
            /** Entity Id */
            entity_id?: string | null;
            /** Fact Id */
            fact_id?: string | null;
            /** Kind */
            kind?: ("character" | "place" | "item" | "faction" | "concept") | null;
            knowledge?: components["schemas"]["KnowledgeDraft"] | null;
            /** Name */
            name?: string | null;
            /** Object */
            object?: string | null;
            /** Predicate */
            predicate?: string | null;
            profile?: components["schemas"]["ProfileDraft"] | null;
            /** Statement */
            statement?: string | null;
            /** Subject */
            subject?: string | null;
            /** Summary */
            summary?: string | null;
        };
        /** PickIn */
        PickIn: {
            /** Target Branch Id */
            target_branch_id: string;
        };
        /** PlaceholderIn */
        PlaceholderIn: {
            /** Function */
            function: string;
            /** Target */
            target?: string | null;
        };
        /** PlanIn */
        PlanIn: {
            /** Plan */
            plan?: {
                [key: string]: unknown;
            } | null;
        };
        /** ProfileDraft */
        ProfileDraft: {
            /** Initial Beliefs */
            initial_beliefs?: string[] | null;
            /** Motivation */
            motivation?: string | null;
            /** Persona */
            persona?: string | null;
            /** Play Notes */
            play_notes?: string | null;
            /** Voice */
            voice?: string | null;
        };
        /**
         * ProfileIn
         * @description 角色档案的部分更新（缺省的字段不改；entity_id 等服务端字段忽略）。
         */
        ProfileIn: {
            /** Initial Beliefs */
            initial_beliefs?: string[] | null;
            /** Motivation */
            motivation?: string | null;
            /** Persona */
            persona?: string | null;
            /** Play Notes */
            play_notes?: string | null;
            /** Sheet */
            sheet?: {
                [key: string]: unknown;
            } | null;
            /** Voice */
            voice?: string | null;
        };
        /** PromoteIn */
        PromoteIn: {
            knowledge?: components["schemas"]["KnowledgeIn"] | null;
            /** Presentation */
            presentation?: ("boxed" | "gm_notes") | null;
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
        /** ReadingOut */
        ReadingOut: {
            /** Content */
            content: string;
            /**
             * Format
             * @default markdown
             * @constant
             */
            format: "markdown";
        };
        /**
         * RealtimeAccepted
         * @description ``authoring.send`` 已登记（或重发的同一条早已登记）。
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
         * @description 连接建立后的第一条消息。``token`` 为访问口令或客人令牌；本机未设口令时可为空。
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
         * @description 让创作助手回复一条消息；在后台生成，断开连接不会打断。同一个 ``reply_id`` 再发不会再生成。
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
        RealtimeClientMessage: components["schemas"]["RealtimeAuth"] | components["schemas"]["RealtimeSubscribe"] | components["schemas"]["RealtimeUnsubscribe"] | components["schemas"]["RealtimeAuthoringSend"] | components["schemas"]["RealtimeAuthoringCancel"];
        /**
         * RealtimeError
         * @description 某条消息处理失败；带上对应的 ``sub`` 或 ``reply_id``。连接保持。
         */
        RealtimeError: {
            code: components["schemas"]["ErrorCode"];
            /** Detail */
            detail: string;
            /**
             * Reply Id
             * @default null
             */
            reply_id: string | null;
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
         * @description 一帧事件。``id`` 是续传游标；没有 ``id`` 的帧不进缓冲（如助手回复的累计正文、订阅快照）。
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
         * @description 认证通过。``boot_id`` 每次进程启动都不同：变了说明续传缓冲已清空。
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
         * @description 游标已不在缓冲里（过期或进程重启）：客户端须重新读取这个订阅涉及的数据。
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
        RealtimeServerMessage: components["schemas"]["RealtimeReady"] | components["schemas"]["RealtimeSubscribed"] | components["schemas"]["RealtimeEvent"] | components["schemas"]["RealtimeResync"] | components["schemas"]["RealtimeAccepted"] | components["schemas"]["RealtimeError"] | components["schemas"]["RealtimeHeartbeat"];
        /**
         * RealtimeSubscribe
         * @description 订阅一个话题。同一个 ``sub`` 再订阅即替换（例如切换视角）。``cursor`` 是这个订阅上次收到的帧 id。
         */
        RealtimeSubscribe: {
            /**
             * As Seat
             * @default null
             */
            as_seat: string | null;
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
            kind: "channel" | "world" | "authoring";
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
        /** RedraftIn */
        RedraftIn: {
            /** Name */
            name?: string | null;
        };
        /** ReplyError */
        ReplyError: {
            code: components["schemas"]["ErrorCode"];
            /** Detail */
            detail: string;
        };
        /**
         * ReplyState
         * @description 一条后台回复此刻的状态。只在内存里，保留约十分钟；进程重启后没有。
         */
        ReplyState: {
            /**
             * Answer
             * @description 已生成的正文（累计快照）
             * @default
             */
            answer: string;
            /**
             * Content
             * @description 这次发出的内容；成功后才与回复一起写入对话
             */
            content: string;
            /** Ended At */
            ended_at?: string | null;
            error?: components["schemas"]["ReplyError"] | null;
            /** Reply Id */
            reply_id: string;
            /** @description 成功时写入的这一轮对话 */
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
            /**
             * Status Message
             * @default
             */
            status_message: string;
        };
        /** RequestIn */
        RequestIn: {
            /**
             * Kind
             * @default private
             * @enum {string}
             */
            kind: "private" | "ooc";
            /** Seat Id */
            seat_id?: string | null;
            /** With Seat Ids */
            with_seat_ids: string[];
        };
        /** ResolveIn */
        ResolveIn: {
            /**
             * Choice
             * @enum {string}
             */
            choice: "keep_existing" | "take_new" | "both_as_claim" | "both_hold";
        };
        /** RetractIn */
        RetractIn: {
            /** Note */
            note?: string | null;
        };
        /** ReviseIn */
        ReviseIn: {
            /** Statement */
            statement: string;
            structured?: components["schemas"]["TripleIn"] | null;
        };
        /** RunRoundsIn */
        RunRoundsIn: {
            /**
             * Rounds
             * @default 1
             */
            rounds: number;
        };
        /** SceneIn */
        SceneIn: {
            /** Place */
            place?: string | null;
            /** Setting */
            setting?: string | null;
            /** Time */
            time?: string | null;
        };
        /**
         * SearchCapabilities
         * @description 联网检索是否可用（设置页与创作面板据此显示开关）。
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
        /** SeatIn */
        SeatIn: {
            /** Entity Id */
            entity_id: string;
            /** Occupant */
            occupant?: components["schemas"]["OccupantIn"] | ("agent" | "human" | "vacant") | null;
        };
        /**
         * SessionDetailView
         * @description 对话详情，另带最近一次后台回复的状态（只在内存里保留约十分钟；进程重启后为空）。
         *
         *     回复由实时连接的 ``authoring.send`` 发起（30-contracts/02-realtime.md）；断线或刷新后靠它重读：
         *     ``running`` → 继续订阅进度；``succeeded`` → 这一轮已在 ``messages`` 里；没有、又不在 ``messages`` 里 → 已中断。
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
            /** Loop */
            loop?: ("pydantic_ai" | "claude_sdk" | "codex" | "kimi_code" | "opencode" | "antigravity") | null;
            /**
             * Title
             * @default
             */
            title: string;
        };
        /** SkillDto */
        SkillDto: {
            /** Description */
            description: string;
            /** Name */
            name: string;
            /**
             * Source
             * @description builtin = 随 Fireside 发布；否则是技能根目录的路径
             */
            source: string;
        };
        /** SkipIn */
        SkipIn: {
            /**
             * Mode
             * @default skip
             * @enum {string}
             */
            mode: "skip" | "let_agent";
            /** Seat Id */
            seat_id: string;
        };
        /** SourceIn */
        SourceIn: {
            /** Branch Id */
            branch_id?: string | null;
            /** To Act Id */
            to_act_id?: string | null;
            /** World Id */
            world_id?: string | null;
        };
        /** StoryTheme */
        StoryTheme: {
            /** Channel Id */
            channel_id: string;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Name */
            name: string;
            /** Revision */
            revision: number;
            /**
             * Source
             * @enum {string}
             */
            source: "generated" | "template" | "custom";
            spec: components["schemas"]["ThemeSpec"];
            /** Template Id */
            template_id: string | null;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
        };
        /** StyleIn */
        StyleIn: {
            /**
             * Is Default
             * @default false
             */
            is_default: boolean;
            /** Model */
            model?: string | null;
            /** Name */
            name: string;
            /** Negative */
            negative?: string | null;
            /** Options */
            options?: {
                [key: string]: unknown;
            };
            /**
             * Prompt Prefix
             * @default
             */
            prompt_prefix: string;
            /**
             * Prompt Suffix
             * @default
             */
            prompt_suffix: string;
            /** Reference Asset Ids */
            reference_asset_ids?: string[];
        };
        /** SubChannelIn */
        SubChannelIn: {
            /** Cue Level */
            cue_level?: ("none" | "observable_cue") | null;
            /**
             * Kind
             * @enum {string}
             */
            kind: "private" | "director" | "adjudication" | "ooc";
            /** Member Seat Ids */
            member_seat_ids?: string[];
            /** Place Hint */
            place_hint?: string | null;
        };
        /** SuggestIn */
        SuggestIn: {
            /** Axis */
            axis: string;
        };
        /** TextIn */
        TextIn: {
            /** Text */
            text: string;
        };
        /** ThemeApplyIn */
        ThemeApplyIn: {
            /** Expected Revision */
            expected_revision: number;
            /** Template Id */
            template_id: string;
        };
        /** ThemeBackground */
        ThemeBackground: {
            /** Angle */
            angle: number;
            /** Color */
            color: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "solid" | "gradient" | "pattern";
            /** Opacity */
            opacity: number;
            /**
             * Pattern
             * @enum {string}
             */
            pattern: "none" | "grain" | "grid";
            /** Secondary */
            secondary: string;
        };
        /** ThemeGenerateIn */
        ThemeGenerateIn: {
            /** Expected Revision */
            expected_revision?: number | null;
        };
        /** ThemePalette */
        ThemePalette: {
            /** Accent */
            accent: string;
            /** Accent Text */
            accent_text: string;
            /** Background */
            background: string;
            /** Border */
            border: string;
            /** Danger */
            danger: string;
            /** Info */
            info: string;
            /** Muted */
            muted: string;
            /** Panel */
            panel: string;
            /** Success */
            success: string;
            /** Surface */
            surface: string;
            /** Text */
            text: string;
            /** Warning */
            warning: string;
        };
        /** ThemeSpec */
        ThemeSpec: {
            background: components["schemas"]["ThemeBackground"];
            dark: components["schemas"]["ThemePalette"];
            /**
             * Density
             * @default comfortable
             * @enum {string}
             */
            density: "comfortable" | "compact";
            light: components["schemas"]["ThemePalette"];
            /**
             * Radius
             * @default soft
             * @enum {string}
             */
            radius: "soft" | "square" | "round";
            /**
             * Typography
             * @default sans
             * @enum {string}
             */
            typography: "sans" | "serif";
            /**
             * Version
             * @default 1
             * @constant
             */
            version: 1;
        };
        /** ThemeTemplate */
        ThemeTemplate: {
            /** Builtin */
            builtin: boolean;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Description */
            description: string;
            /** Id */
            id: string;
            /** Name */
            name: string;
            spec: components["schemas"]["ThemeSpec"];
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
        };
        /** ThemeTemplateIn */
        ThemeTemplateIn: {
            /**
             * Description
             * @default
             */
            description: string;
            /** Name */
            name: string;
            spec: components["schemas"]["ThemeSpec"];
        };
        /** ThemeUpdateIn */
        ThemeUpdateIn: {
            /** Expected Revision */
            expected_revision: number;
            /** Name */
            name: string;
            spec: components["schemas"]["ThemeSpec"];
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
        /**
         * TraceContextDto
         * @description 这次调用所用的上下文构建记录：区块、检索与缓存统计（未记录时为 null）。
         */
        TraceContextDto: {
            /**
             * Cache Hits
             * @default 0
             */
            cache_hits: number;
            /**
             * Cache Misses
             * @default 0
             */
            cache_misses: number;
            /**
             * Llm Calls
             * @default 0
             */
            llm_calls: number;
            /** Notes */
            notes?: string[];
            /**
             * Retrieval
             * @default
             */
            retrieval: string;
            /** Sections */
            sections?: components["schemas"]["ContextSectionDto"][];
            /** Truncated */
            truncated?: string[];
        };
        /** TripleIn */
        TripleIn: {
            /** Object */
            object: string | {
                [key: string]: string;
            };
            /** Predicate */
            predicate: string;
            /** Qualifier */
            qualifier?: string | null;
            /** Subject */
            subject: string;
        };
        /** TurnOutputDto */
        TurnOutputDto: {
            /** Action */
            action?: string | null;
            /** Speech */
            speech?: string | null;
        };
        /** UseIn */
        UseIn: {
            /** Title */
            title?: string | null;
        };
        /** UseOut */
        UseOut: {
            /** Act Id */
            act_id: string;
            /** Branch Id */
            branch_id: string;
            /** Channel Id */
            channel_id: string;
            /** Source Version Id */
            source_version_id: string;
            /** World Id */
            world_id: string;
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
        /** VersionDetailOut */
        VersionDetailOut: {
            reading: components["schemas"]["ReadingOut"];
            version: components["schemas"]["VersionOut"];
            work: components["schemas"]["WorkOut"];
        };
        /** VersionOut */
        VersionOut: {
            /** Acts Count */
            acts_count: number;
            /** Branch Id */
            branch_id: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Id */
            id: string;
            /** Number */
            number: number;
            /**
             * Status
             * @enum {string}
             */
            status: "published" | "withdrawn";
            /** To Act Id */
            to_act_id: string | null;
            /** Withdrawn At */
            withdrawn_at: string | null;
            /** Work Id */
            work_id: string;
            /** World Id */
            world_id: string;
        };
        /** VoiceLinesIn */
        VoiceLinesIn: {
            /** Act Ids */
            act_ids?: string[];
            /**
             * Dry Run
             * @default false
             */
            dry_run: boolean;
            /** Event Ids */
            event_ids?: string[];
            /**
             * Mode
             * @default missing
             * @enum {string}
             */
            mode: "missing" | "stale" | "all";
        };
        /** VoiceProfileIn */
        VoiceProfileIn: {
            /** Entity Id */
            entity_id?: string | null;
            /** Model */
            model?: string | null;
            /** Options */
            options?: {
                [key: string]: unknown;
            };
            /** Sample Asset Id */
            sample_asset_id?: string | null;
            /**
             * Sample Text
             * @default
             */
            sample_text: string;
        };
        /** WorkDetailOut */
        WorkDetailOut: {
            /** Versions */
            versions: components["schemas"]["VersionOut"][];
            work: components["schemas"]["WorkOut"];
        };
        /** WorkIn */
        WorkIn: {
            /** Branch Id */
            branch_id?: string | null;
            /**
             * Description
             * @default
             */
            description: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "module" | "script";
            /** Title */
            title: string;
            /** To Act Id */
            to_act_id?: string | null;
            /** World Id */
            world_id?: string | null;
        };
        /** WorkOut */
        WorkOut: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Description */
            description: string;
            /** Id */
            id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "module" | "script";
            /** Latest Version Id */
            latest_version_id: string | null;
            /** Latest Version Number */
            latest_version_number: number | null;
            /** Title */
            title: string;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
            /** Versions Count */
            versions_count: number;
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
        };
        /** WorldPatch */
        WorldPatch: {
            /** Description */
            description?: string | null;
            /** License Note */
            license_note?: string | null;
            /** Name */
            name?: string | null;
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
    acts_get: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                act_id: string;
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
    acts_delete: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                act_id: string;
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
    acts_update: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                act_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ActPatch"];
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
    curation_annotations_create: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                act_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AnnotationIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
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
    curation_candidates: {
        parameters: {
            query?: {
                as_seat?: string | null;
                status?: string | null;
            };
            header?: never;
            path: {
                act_id: string;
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
                    "application/json": unknown[];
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
    acts_commit: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                act_id: string;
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
    acts_suggest: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                act_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SuggestIn"];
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
    acts_narrate: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                act_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TextIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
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
    acts_quote: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                act_id: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["PlanIn"] | null;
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
    acts_redo: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                act_id: string;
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
    timeline_redraft: {
        parameters: {
            query?: {
                as_seat?: string | null;
                force?: boolean;
            };
            header?: never;
            path: {
                act_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RedraftIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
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
    insight_reminders: {
        parameters: {
            query?: {
                as_seat?: string | null;
                timing?: ("pre" | "post") | null;
            };
            header?: never;
            path: {
                act_id: string;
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
                    "application/json": unknown[];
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
    subchannels_requests: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                act_id: string;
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
                    }[];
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
    subchannels_request_create: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                act_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RequestIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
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
    acts_run: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                act_id: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["PlanIn"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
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
    subchannels_list: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                act_id: string;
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
                    }[];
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
    subchannels_create: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                act_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SubChannelIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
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
    acts_summarize: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                act_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            202: {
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
    agent_loops_list: {
        parameters: {
            query?: {
                as_seat?: string | null;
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
    agent_templates_list: {
        parameters: {
            query?: {
                as_seat?: string | null;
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
                    "application/json": components["schemas"]["AgentTemplateDto"][];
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
    agent_templates_update: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                role: "actor" | "director" | "narrator" | "summarizer" | "direction_assistant" | "driver" | "authoring_assistant";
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
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                role: "actor" | "director" | "narrator" | "summarizer" | "direction_assistant" | "driver" | "authoring_assistant";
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
            query?: {
                as_seat?: string | null;
            };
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
    curation_annotations_update: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                annotation_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AnnotationPatch"];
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
    authoring_capabilities: {
        parameters: {
            query?: {
                as_seat?: string | null;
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
                    "application/json": components["schemas"]["Capabilities"];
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
    authoring_proposals_get: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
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
            query?: {
                as_seat?: string | null;
            };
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
            query?: {
                as_seat?: string | null;
            };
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
            query?: {
                as_seat?: string | null;
            };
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
            query?: {
                as_seat?: string | null;
            };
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
            query?: {
                as_seat?: string | null;
            };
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
    timeline_branch_update: {
        parameters: {
            query?: {
                as_seat?: string | null;
                force?: boolean;
            };
            header?: never;
            path: {
                branch_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BranchPatch"];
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
    acts_create: {
        parameters: {
            query?: {
                as_seat?: string | null;
                force?: boolean;
            };
            header?: never;
            path: {
                branch_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["OpenActIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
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
    acts_advance: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                branch_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AdvanceIn"];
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
    timeline_lineage: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                branch_id: string;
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
                    }[];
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
    curation_adopt: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                candidate_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AdoptIn"];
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
    curation_discard: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                candidate_id: string;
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
    channels_list: {
        parameters: {
            query?: {
                as_seat?: string | null;
                include_archived?: boolean;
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
                    }[];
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
    channels_create: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChannelIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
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
    channels_get: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
    channels_delete: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
    channels_update: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChannelPatch"];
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
    agents_traces: {
        parameters: {
            query?: {
                act_id?: string | null;
                as_seat?: string | null;
                limit?: number;
                run_id?: string | null;
                seat_id?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
    agents_list: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
                    "application/json": components["schemas"]["AgentProfileDto"][];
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
    agents_upsert: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AgentProfileIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AgentProfileDto"];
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
    agents_reset: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
                profile_id: string;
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
                    "application/json": components["schemas"]["AgentProfileDto"];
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
    agents_invoke: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["InvokeIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["InvokeOut"];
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
    curation_annotations: {
        parameters: {
            query?: {
                as_seat?: string | null;
                kind?: string | null;
                status?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
                    "application/json": unknown[];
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
    timeline_branch: {
        parameters: {
            query?: {
                as_seat?: string | null;
                force?: boolean;
            };
            header?: never;
            path: {
                channel_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BranchIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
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
    timeline_canon: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CanonIn"];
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
    insight_compare: {
        parameters: {
            query?: {
                a?: string | null;
                as_seat?: string | null;
                b?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
    curation_conflicts: {
        parameters: {
            query?: {
                act?: string | null;
                as_seat?: string | null;
                status?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
                    }[];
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
    insight_diagnostics: {
        parameters: {
            query?: {
                as_seat?: string | null;
                branch?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
    channels_event_graph: {
        parameters: {
            query?: {
                as_seat?: string | null;
                author?: string | null;
                branch?: string | null;
                direction?: "both" | "incoming" | "outgoing";
                edge_kinds?: ("chronological" | "participation" | "relation")[] | null;
                focus?: string | null;
                from_depth?: number | null;
                hops?: number;
                kind?: ("narration" | "speech" | "action" | "direction_note" | "degraded_summary" | "adjudication_process" | "adjudication_result" | "ooc" | "system" | "request" | "inner_monologue") | null;
                limit?: number;
                q?: string | null;
                to_depth?: number | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
                    "application/json": components["schemas"]["EventGraphView"];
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
    insight_fold: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FoldIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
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
    access_invite: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
    channels_permissions: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
    channels_permissions_update: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
            };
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
    channels_screen: {
        parameters: {
            query?: {
                as_seat?: string | null;
                before_depth?: number | null;
                branch?: string | null;
                focus_act_id?: string | null;
                from_act?: string | null;
                limit_acts?: number | null;
                to_act?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
    channels_seats: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
                    }[];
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
    channels_seats_create: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SeatIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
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
    channels_settings: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
    channels_settings_update: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
            };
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
    media_slots: {
        parameters: {
            query?: {
                act?: string | null;
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
    themes_story_get: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
                    "application/json": components["schemas"]["StoryTheme"];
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
    themes_story_update: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ThemeUpdateIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["StoryTheme"];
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
    themes_story_apply: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ThemeApplyIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["StoryTheme"];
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
    themes_story_generate: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ThemeGenerateIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["StoryTheme"];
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
    timeline_get: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
    channels_usage: {
        parameters: {
            query?: {
                act?: string | null;
                as_seat?: string | null;
                branch?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
    voice_lines: {
        parameters: {
            query?: {
                act_ids?: string[];
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
                    }[];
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
    voice_lines_enqueue: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["VoiceLinesIn"];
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
    voice_line_audio: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
                event_id: string;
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
    voice_lines_cancel: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                channel_id: string;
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
                        [key: string]: number;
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
    curation_resolve: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                conflict_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ResolveIn"];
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
    health_doctor: {
        parameters: {
            query?: {
                as_seat?: string | null;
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
    entities_get: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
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
    entities_delete: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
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
    entities_update: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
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
    transfer_export: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ExportIn"];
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
    transfer_export_get: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                export_id: string;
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
    transfer_export_delete: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                export_id: string;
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
    transfer_download: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                export_id: string;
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
    transfer_preview: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                export_id: string;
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
                    "text/html": string;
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
    facts_get: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                fact_id: string;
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
    media_illustrations: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                fact_id: string;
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
                    }[];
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
    facts_knowledge: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                fact_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["KnowledgePatch"];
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
    facts_pick: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                fact_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PickIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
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
    facts_promote: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                fact_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PromoteIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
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
    facts_retract: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                fact_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RetractIn"];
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
    facts_revise: {
        parameters: {
            query?: {
                as_seat?: string | null;
                at_draft_act?: string | null;
            };
            header?: never;
            path: {
                fact_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReviseIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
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
    transfer_import_get: {
        parameters: {
            query?: {
                as_seat?: string | null;
                cursor?: string | null;
                kind?: ("entity" | "fact") | null;
                limit?: number;
                status?: ("proposed" | "accepted" | "rejected" | "conflicted") | null;
            };
            header?: never;
            path: {
                import_id: string;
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
    transfer_accept: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                import_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ItemsIn"];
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
    transfer_reject: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                import_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ItemsIn"];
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
    transfer_resume: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                import_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            202: {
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
    transfer_import_module: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_transfer_import_module"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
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
    transfer_import_novel: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_transfer_import_novel"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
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
    transfer_import_rulebook: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_transfer_import_rulebook"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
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
    transfer_import_script: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_transfer_import_script"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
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
    access_invite_delete: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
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
    access_me: {
        parameters: {
            query?: {
                as_seat?: string | null;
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
    media_upload_global: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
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
            query?: {
                as_seat?: string | null;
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
                as_seat?: string | null;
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
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                asset_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AssetPatch"];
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
            query?: {
                as_seat?: string | null;
                variant?: ("thumb" | "medium") | null;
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
            query?: {
                as_seat?: string | null;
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
    media_unbind: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                binding_id: string;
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
    media_binding_knowledge: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                binding_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BindingKnowledgeIn"];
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
    media_gc: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["GcIn"];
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
    media_generation_get: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                job_id: string;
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
    media_generation_cancel: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                job_id: string;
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
    media_models: {
        parameters: {
            query?: {
                as_seat?: string | null;
                modality?: components["schemas"]["Modality"] | null;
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
                    }[];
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
    settings_models: {
        parameters: {
            query?: {
                as_seat?: string | null;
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
                    }[];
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
    insight_dismiss: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                reminder_id: string;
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
    insight_use: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                reminder_id: string;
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
    acts_run_get: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                run_id: string;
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
    acts_cancel: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                run_id: string;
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
    acts_human_turn: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                run_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["HumanTurnIn"];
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
    acts_skip_turn: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                run_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SkipIn"];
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
    health_samples: {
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
    health_install: {
        parameters: {
            query?: {
                as_seat?: string | null;
                fresh?: boolean;
            };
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
    channels_seats_delete: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                seat_id: string;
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
    channels_seats_update: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                seat_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["OccupantPatch"];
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
    settings_agent_loop_update: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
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
    settings_media_routing: {
        parameters: {
            query?: {
                as_seat?: string | null;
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
    settings_media_routing_update: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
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
    settings_model_catalog: {
        parameters: {
            query?: {
                as_seat?: string | null;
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
                    "application/json": components["schemas"]["ModelCatalogOut"];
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
    settings_model_catalog_refresh: {
        parameters: {
            query?: {
                as_seat?: string | null;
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
                    "application/json": components["schemas"]["ModelCatalogOut"];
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
    settings_model_defaults: {
        parameters: {
            query?: {
                as_seat?: string | null;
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
    settings_model_defaults_update: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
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
                    "application/json": {
                        [key: string]: unknown;
                    };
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
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
        };
    };
    settings_preferences_update: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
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
    settings_providers: {
        parameters: {
            query?: {
                as_seat?: string | null;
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
    settings_providers_update: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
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
            query?: {
                as_seat?: string | null;
                kind?: ("text" | "media") | null;
            };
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
    media_styles_delete: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                preset_id: string;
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
    media_styles_update: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                preset_id: string;
            };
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
    subchannels_get: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                sub_id: string;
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
    subchannels_close: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                sub_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CloseIn"];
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
    subchannels_message: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                sub_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MessageIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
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
    subchannels_run: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                sub_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RunRoundsIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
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
    acts_task_get: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                task_id: string;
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
    acts_task_cancel: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                task_id: string;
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
    themes_templates_list: {
        parameters: {
            query?: {
                as_seat?: string | null;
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
                    "application/json": components["schemas"]["ThemeTemplate"][];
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
    themes_templates_create: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ThemeTemplateIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ThemeTemplate"];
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
                act?: string | null;
                as_seat?: string | null;
                branch?: string | null;
                channel?: string | null;
                job?: string | null;
                limit?: number;
                modality?: ("text" | "image" | "audio" | "embedding") | null;
                period?: string | null;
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
    voice_profile_delete: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                profile_id: string;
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
    publications_version_get: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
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
                    "application/json": components["schemas"]["VersionDetailOut"];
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
    publications_use: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                version_id: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["UseIn"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UseOut"];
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
    publications_withdraw: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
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
                    "application/json": components["schemas"]["VersionOut"];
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
    publications_list: {
        parameters: {
            query?: {
                as_seat?: string | null;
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
                    "application/json": components["schemas"]["WorkOut"][];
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
    publications_create: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["WorkIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CreatedOut"];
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
    publications_work_get: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                work_id: string;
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
                    "application/json": components["schemas"]["WorkDetailOut"];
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
    publications_version_create: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                work_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SourceIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["VersionOut"];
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
            query?: {
                as_seat?: string | null;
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
                    }[];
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
    worlds_create: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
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
    worlds_delete: {
        parameters: {
            query?: {
                as_seat?: string | null;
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
            query?: {
                as_seat?: string | null;
            };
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
    authoring_generate: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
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
                as_seat?: string | null;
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
            query?: {
                as_seat?: string | null;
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
            query?: {
                as_seat?: string | null;
            };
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
    insight_dead_facts: {
        parameters: {
            query: {
                as_seat?: string | null;
                branch: string;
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
                    "application/json": unknown[];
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
                as_seat?: string | null;
                include_archived?: boolean;
                kind?: string | null;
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
                    "application/json": {
                        [key: string]: unknown;
                    }[];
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
            query?: {
                as_seat?: string | null;
            };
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
    facts_list: {
        parameters: {
            query?: {
                as_of_act?: string | null;
                as_seat?: string | null;
                branch?: string | null;
                channel?: string | null;
                effective?: boolean | null;
                layer?: string | null;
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
                    "application/json": {
                        [key: string]: unknown;
                    }[];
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
    facts_create: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FactIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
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
    worlds_fork: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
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
    worlds_graph: {
        parameters: {
            query?: {
                as_of_act?: string | null;
                as_seat?: string | null;
                branch?: string | null;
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
    media_list: {
        parameters: {
            query?: {
                as_seat?: string | null;
                bound_to?: string | null;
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
            query?: {
                as_seat?: string | null;
            };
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
    media_bindings: {
        parameters: {
            query: {
                as_seat?: string | null;
                target: string;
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
                    "application/json": unknown[];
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
    media_bind: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BindIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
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
    media_generations: {
        parameters: {
            query?: {
                as_seat?: string | null;
                cursor?: string | null;
                limit?: number;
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
    media_generate: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["GenerationIn"];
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
    media_draft: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DraftIn"];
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
    media_styles: {
        parameters: {
            query?: {
                as_seat?: string | null;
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
                    "application/json": unknown[];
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
    media_styles_create: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["StyleIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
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
    media_styles_default: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DefaultStyleIn"];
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
                    } | null;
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
    voice_profiles: {
        parameters: {
            query?: {
                as_seat?: string | null;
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
                    }[];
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
    voice_profile_save: {
        parameters: {
            query?: {
                as_seat?: string | null;
            };
            header?: never;
            path: {
                world_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["VoiceProfileIn"];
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
}

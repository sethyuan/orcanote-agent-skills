[中文 README](./README.zh.md)

# orcanote-agent-skills

Agents and skills for Orca Note.

## Project Purpose

This project provides custom Agents and Skills for Orca Note, extending AI Agent's abilities to perform more complex tasks and operations with Orca Note.

## Custom Agents

Custom Agents are located in the `agents/` directory.

- **Orca Note** - Assist with managing and querying notes in Orca Note.

### How to Use Agents

Please consult your AI Agent's documentation for how to use custom agents.

## Custom Skills

Custom Skills are located in the `skills/` directory. Each Skill is an independent functional module that provides specific knowledge about how to use Orca Note.

### Included Skills

- **orcanote-date** - Guide for obtaining the date of a block in Orca Note.
- **orcanote-markdown** - Create and edit Orca Note Flavored Markdown with callouts, highlights, etc.
- **orcanote-mermaid** - Comprehensive guide for creating software diagrams using Mermaid syntax.
- **orcanote-query** - Guide for querying/searching data (blocks) in Orca Note.
- **orcanote-reminder** - Guide for creating and managing reminders in Orca Note.
- **orcanote-template** - Guide for creating reusable templates in Orca Note.
- **orcanote-whiteboard** - Guide for creating Excalidraw-based whiteboards in Orca Note.
- **web-clip-to-orca-note** - Guide for clipping a web page into Orca Note: images saved as AVIF in the note repository, and a structured summary filed under a tagged heading in today's journal.

### How to Use Skills

1. Consult your AI Agent's documentation for details.
2. Usually placing the skills into the `skills/` directory would be sufficient.

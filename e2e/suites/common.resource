*** Settings ***
Library    Collections
Library    String
Library    TeleqwenLibrary

*** Variables ***
${UNKNOWN ERROR}    Could not complete the request. Try again.

*** Keywords ***
Ask
    [Documentation]    Send a message and check the exact reply.
    [Arguments]    ${text}    ${expected}    ${chat}=1
    Send Message    ${text}    ${chat}
    Reply Should Be    ${expected}    ${chat}

Exchange
    [Documentation]    Complete a question and answer with the scripted Qwen.
    [Arguments]    ${question}    ${answer}    ${chat}=1
    Qwen Will Answer    ${answer}
    Ask    ${question}    ${answer}    ${chat}

Use Tool
    [Documentation]    Qwen calls a tool, then answers "done".
    [Arguments]    ${tool}    &{arguments}
    Qwen Will Call    ${tool}    &{arguments}
    Exchange    use ${tool}    done

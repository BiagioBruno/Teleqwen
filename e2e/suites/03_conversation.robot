*** Settings ***
Documentation    Conversation with Qwen and delivery of the replies.
Resource         common.resource
Test Setup       Reset Environment
Test Teardown    Stop Bot
Test Tags        scripted

*** Test Cases ***
Qwen Receives The Previous Messages
    [Tags]    positive
    Start Bot
    Exchange    my name is Ada    hello Ada
    Exchange    what is my name?    Ada
    ${context}=    Context Sent To Qwen
    Should Be Equal    ${context}    ${{['my name is Ada', 'hello Ada', 'what is my name?']}}

Typing Is Shown While Qwen Is Working
    [Tags]    positive
    Start Bot
    Qwen Will Answer    done    delay=5
    Ask    take your time    done
    ${count}=    Typing Count
    Should Be True    ${count} >= 2

Long Reply Is Split Without Losing Text
    [Tags]    positive
    Start Bot
    ${answer}=    Evaluate    '\\n\\n'.join(str(n) + ' 😀' * 300 for n in range(8))
    Qwen Will Answer    ${answer}
    Send Message    write a lot
    ${received}=    Set Variable    ${EMPTY}
    WHILE    len($received) < len($answer)    limit=10
        ${part}=    Wait For Reply
        Should Be True    len($part) <= 2000
        ${received}=    Set Variable    ${received}${part}
    END
    Should Be Equal    ${received}    ${answer}

Cut Off Reply Is Marked But Saved Clean
    [Tags]    positive
    Start Bot
    Qwen Will Answer    a long story    done_reason=length
    Send Message    tell me a story
    Reply Should Contain    [Reply cut off: length limit reached]
    ${history}=    Saved History
    Should Be Equal    ${history}    ${{['tell me a story', 'a long story']}}

Messages Are Answered In Order
    [Tags]    positive
    Start Bot
    Qwen Will Answer    first answer    delay=1
    Qwen Will Answer    second answer
    Send Message    first
    Send Message    second
    Reply Should Be    first answer
    Reply Should Be    second answer

Failure Is Explained And Does Not Change The Conversation
    [Documentation]    Every failure has its own message. The next question works.
    [Tags]    negative
    Start Bot
    Exchange    hello    hi
    Qwen Will Fail    500
    Ask    one    Ollama returned an error (HTTP 500).
    Qwen Will Fail    404
    Ask    two    Model not available. Run: ollama pull qwen3.5:2b
    Qwen Will Return    not json
    Ask    three    Ollama returned an empty or invalid response.
    Qwen Will Answer    ${SPACE}
    Ask    four    Ollama returned an empty or invalid response.
    ${history}=    Saved History
    Should Be Equal    ${history}    ${{['hello', 'hi']}}
    Exchange    again    welcome back

Lost Connection To Ollama Is Explained
    [Tags]    negative
    Start Bot    OLLAMA_URL=http://localhost:11434    FAKE_OLLAMA=
    Qwen Will Answer    never seen    delay=3
    Send Message    hello
    Sleep    1s
    Kill Program    /e2e/bin/ollama
    Reply Should Be    Cannot reach Ollama. Check that it is running.

Slow Reply Is Stopped
    [Tags]    negative
    Start Bot    TELEQWEN_REQUEST_TIMEOUT=2
    Qwen Will Answer    too late    delay=6
    Send Message    hello
    ${text}=    Wait For Reply    timeout=5
    Should Contain    ${text}    too long
    App File Should Not Contain History

Endless Tool Calls Are Stopped
    [Tags]    negative
    Start Bot
    FOR    ${_}    IN RANGE    5
        Qwen Will Call    current_time
    END
    Ask    what time is it?    I could not complete the request in a reasonable number of steps.
    ${offered}=    Tools Offered To Qwen
    Should Be Empty    ${offered}
    ${count}=    Request Count
    Should Be Equal As Integers    ${count}    5

*** Keywords ***
App File Should Not Contain History
    ${history}=    Saved History
    Should Be Empty    ${history}

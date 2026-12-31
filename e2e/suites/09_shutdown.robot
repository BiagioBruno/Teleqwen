*** Settings ***
Documentation    Stopping the bot, and privacy of the log.
Resource         common.resource
Test Setup       Reset Environment
Test Teardown    Stop Bot
Test Tags        scripted

*** Test Cases ***
Every Stop Signal Closes The Bot And Ollama
    [Tags]    positive
    FOR    ${signal}    IN    SIGINT    SIGTERM    SIGHUP
        Start Bot    OLLAMA_URL=http://localhost:11434
        Send Signal    ${signal}
        Bot Should Exit    0    timeout=8
        Local Ollama Should Not Be Running
    END

Log Does Not Contain Private Data
    [Tags]    positive
    Start Bot
    Qwen Will Call    save_note    text=private-note
    Exchange    private-question    private-answer
    Log Should Contain    Executing tool: save_note
    Log Should Not Contain    private-
    Token Should Not Be In The Log

Stop During A Reply Is Immediate
    [Tags]    negative
    Start Bot    OLLAMA_URL=http://localhost:11434
    Qwen Will Answer    too late    delay=15
    Send Message    write a long story
    Send Message    waiting
    Sleep    1s
    Send Signal    SIGTERM
    Bot Should Exit    0    timeout=8
    Reply Should Be    The bot is stopping. Send your message again later.
    There Should Be No Reply
    Local Ollama Should Not Be Running

Repeated Signals Do Not Leave Ollama Running
    [Tags]    negative
    Start Bot    OLLAMA_URL=http://localhost:11434
    FOR    ${signal}    IN    SIGINT    SIGINT    SIGTERM
        Run Keyword And Ignore Error    Send Signal    ${signal}
    END
    Bot Should Exit    0    timeout=8
    Local Ollama Should Not Be Running
